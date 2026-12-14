data "aws_availability_zones" "available" {
  state = "available"
  filter {
    name   = "zone-type"
    values = ["availability-zone"]
  }
}

resource "aws_vpc" "worker" {
  cidr_block           = "10.42.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "${local.prefix}-vpc" }
}

resource "aws_internet_gateway" "worker" {
  vpc_id = aws_vpc.worker.id
  tags   = { Name = "${local.prefix}-igw" }
}

resource "aws_subnet" "public" {
  count             = 2
  vpc_id            = aws_vpc.worker.id
  availability_zone = data.aws_availability_zones.available.names[count.index]
  cidr_block        = cidrsubnet(aws_vpc.worker.cidr_block, 8, count.index)
  tags              = { Name = "${local.prefix}-public-${count.index + 1}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.worker.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.worker.id
  }
  tags = { Name = "${local.prefix}-public" }
}

resource "aws_route_table_association" "public" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

locals {
  isolated_network  = var.networking_profile == "isolated"
  gateway_endpoints = local.isolated_network || var.enable_gateway_endpoints
  interface_endpoints = local.isolated_network ? toset([
    "ecr.api",
    "ecr.dkr",
    "sqs",
    "logs",
    "sts"
  ]) : toset([])
}

resource "aws_subnet" "private" {
  count             = local.isolated_network ? 2 : 0
  vpc_id            = aws_vpc.worker.id
  availability_zone = data.aws_availability_zones.available.names[count.index]
  cidr_block        = cidrsubnet(aws_vpc.worker.cidr_block, 8, count.index + 10)
  tags              = { Name = "${local.prefix}-private-${count.index + 1}" }
}

resource "aws_route_table" "private" {
  count  = local.isolated_network ? 1 : 0
  vpc_id = aws_vpc.worker.id
  tags   = { Name = "${local.prefix}-private" }
}

resource "aws_route_table_association" "private" {
  count          = local.isolated_network ? 2 : 0
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private[0].id
}

# Gateway VPC endpoints for S3 & DynamoDB carry zero hourly cost.
resource "aws_vpc_endpoint" "gateway" {
  for_each          = local.gateway_endpoints ? toset(["s3", "dynamodb"]) : toset([])
  vpc_id            = aws_vpc.worker.id
  service_name      = "com.amazonaws.${var.aws_region}.${each.key}"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = compact(concat([aws_route_table.public.id], aws_route_table.private[*].id))
  tags              = { Name = "${local.prefix}-${each.key}-endpoint" }
}

resource "aws_security_group" "vpc_endpoints" {
  count       = local.isolated_network ? 1 : 0
  name        = "${local.prefix}-endpoints"
  description = "Allow TLS only from within the PixelFlow VPC to interface endpoints."
  vpc_id      = aws_vpc.worker.id
  ingress {
    description = "HTTPS from VPC CIDR"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = [aws_vpc.worker.cidr_block]
  }
  egress = []
  tags   = { Name = "${local.prefix}-endpoints" }
}

resource "aws_vpc_endpoint" "interface" {
  for_each            = local.interface_endpoints
  vpc_id              = aws_vpc.worker.id
  service_name        = "com.amazonaws.${var.aws_region}.${each.key}"
  vpc_endpoint_type   = "Interface"
  private_dns_enabled = true
  subnet_ids          = aws_subnet.private[*].id
  security_group_ids  = [aws_security_group.vpc_endpoints[0].id]
  tags                = { Name = "${local.prefix}-${replace(each.key, ".", "-")}-endpoint" }
}

# Queue consumers have no listener. The VPC resolver supplies DNS.
resource "aws_security_group" "worker" {
  name        = "${local.prefix}-worker"
  description = "No inbound connections. HTTPS egress for AWS APIs."
  vpc_id      = aws_vpc.worker.id
  ingress     = []
  egress {
    description     = "HTTPS outbound to VPC endpoints and AWS Gateway prefix lists"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    cidr_blocks     = [local.isolated_network ? aws_vpc.worker.cidr_block : "0.0.0.0/0"]
    prefix_list_ids = local.isolated_network ? compact([for ep in aws_vpc_endpoint.gateway : ep.prefix_list_id]) : []
  }
  tags = { Name = "${local.prefix}-worker" }
}
