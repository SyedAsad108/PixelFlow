"""Exercise the actual Linux worker locally with a short-lived, scoped AWS session."""

import argparse
import json
import os
import subprocess
import time
from uuid import uuid4

import boto3

from tests.integration.sqs_worker_flow import Verification, check, fixture
from worker.storage_service import image_id


# Pass the temporary session over stdin only. Never mount a host profile, persist
# a credentials file, or put credentials in Docker's image or container config.
START = """
import json, os, sys
os.environ.update(json.loads(sys.stdin.readline()))
os.execv(sys.executable, [sys.executable, "-m", "worker.worker", "--prefix", sys.argv[1]])
"""


def smoke_test(image):
    test = Verification()
    test.prefix = f"uploads/docker-{uuid4().hex}/"
    test.preflight(allow_retained_dlq=True)
    name = "pixelflow-test-" + uuid4().hex[:12]
    region = os.environ["AWS_REGION"]
    scope = f"{region}:{test.account}"
    data, fmt = fixture(0)
    key = test.prefix + "container." + fmt
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": [
                    "sqs:GetQueueAttributes",
                    "sqs:ReceiveMessage",
                    "sqs:DeleteMessage",
                    "sqs:ChangeMessageVisibility",
                ],
                "Resource": f"arn:aws:sqs:{scope}:pixelflow-dev-jobs",
            },
            {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": f"arn:aws:s3:::{test.source}/{key}"},
            {
                "Effect": "Allow",
                "Action": ["s3:PutObject", "s3:GetObject"],
                "Resource": f"arn:aws:s3:::{test.target}/thumbnails/{image_id(key)}.jpg",
            },
            {
                "Effect": "Allow",
                "Action": ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"],
                "Resource": f"arn:aws:dynamodb:{scope}:table/{test.worker.jobs.table}",
                "Condition": {"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": [image_id(key)]}},
            },
        ],
    }
    credentials = boto3.client("sts", region_name=region).get_federation_token(
        Name="PixelFlowLocal", DurationSeconds=900, Policy=json.dumps(policy)
    )["Credentials"]
    command = [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "-i",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=512m",
        "--cpus=0.25",
        "--entrypoint",
        "python",
    ]
    for var in ["AWS_REGION", "QUEUE_URL", "INPUT_BUCKET", "OUTPUT_BUCKET", "DYNAMODB_TABLE"]:
        command += ["--env", var]
    command += [image, "-c", START, test.prefix]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        assert proc.stdin is not None and proc.stdout is not None
        try:
            proc.stdin.write(
                json.dumps(
                    {
                        "AWS_ACCESS_KEY_ID": credentials["AccessKeyId"],
                        "AWS_SECRET_ACCESS_KEY": credentials["SecretAccessKey"],
                        "AWS_SESSION_TOKEN": credentials["SessionToken"],
                    }
                )
                + "\n"
            )
            proc.stdin.close()
            first = proc.stdout.readline()
            print(first.strip())
            check(first and json.loads(first)["event"] == "worker_started", "Container failed before upload")
            test.put("container." + fmt, data)
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                item = test.worker.jobs.get(image_id(key))
                if item.get("status") == "COMPLETED" or proc.poll() is not None:
                    break
                time.sleep(1)
            check(item.get("status") == "COMPLETED", "Container did not complete test job")
            test.verify(key, data)
            print("PASS local container and real SQS, S3, DynamoDB result")
        finally:
            if proc.poll() is None:
                subprocess.run(["docker", "stop", "--timeout", "60", name], timeout=80, check=True)
            code = proc.wait(timeout=15)
            lines = proc.stdout.read().splitlines()
            for line in lines:
                print(line)
            test.cleanup()
        events = [json.loads(line)["event"] for line in lines]
        check(
            code == 0 and "acknowledged" in events and "worker_stopped" in events,
            "Expected a successful acknowledgement and graceful SIGTERM shutdown",
        )
        print("PASS acknowledged, SIGTERM handled, container exited 0")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true", required=True)
    parser.add_argument("--image", default="pixelflow-worker:phase5")
    smoke_test(parser.parse_args().image)
