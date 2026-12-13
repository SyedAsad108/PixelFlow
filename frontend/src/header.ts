// Check encoded dimensions before allocating a browser bitmap. The decoder
// still has to verify the bytes. Production validation belongs to the worker.
export async function inspectHeader(file: File) {
  const bytes = new DataView(await file.arrayBuffer());
  const u8 = (i: number) => bytes.getUint8(i);
  const u16 = (i: number) => bytes.getUint16(i);
  const u32 = (i: number) => bytes.getUint32(i);
  const little24 = (i: number) => bytes.getUint16(i, true) + u8(i + 2) * 65536;
  function dimensions(w: number, h: number) {
    if (!w || !h) throw Error("INVALID_IMAGE");
    if (w * h > 16_000_000) throw Error("PIXEL_LIMIT");
  }
  try {
    if (
      file.type === "image/png" &&
      u32(0) === 0x89504e47 &&
      u32(4) === 0x0d0a1a0a &&
      u32(12) === 0x49484452
    ) {
      for (let i = 8; i + 8 <= bytes.byteLength; i += u32(i) + 12) {
        if (u32(i + 4) === 0x6163544c) throw Error("ANIMATED_IMAGE");
        if (u32(i + 4) === 0x49444154) break;
      }
      return dimensions(u32(16), u32(20));
    }
    if (file.type === "image/jpeg" && u16(0) === 0xffd8) {
      let i = 2;
      while (i < bytes.byteLength && u8(i) === 0xff) {
        while (u8(i) === 0xff) i++;
        const marker = u8(i++);
        if (marker === 0xda || marker === 0xd9 || u16(i) < 2) break;
        if (
          marker >= 0xc0 &&
          marker <= 0xcf &&
          ![0xc4, 0xc8, 0xcc].includes(marker)
        )
          return dimensions(u16(i + 5), u16(i + 3));
        i += u16(i);
      }
    }
    if (
      file.type === "image/webp" &&
      u32(0) === 0x52494646 &&
      u32(8) === 0x57454250
    ) {
      if (u32(12) === 0x56503858) {
        if (u8(20) & 2) throw Error("ANIMATED_IMAGE");
        return dimensions(little24(24) + 1, little24(27) + 1);
      }
      if (u32(12) === 0x5650384c && u8(20) === 47) {
        const bits = bytes.getUint32(21, true);
        return dimensions((bits & 16383) + 1, ((bits >>> 14) & 16383) + 1);
      }
      if (u32(12) === 0x56503820)
        return dimensions(
          bytes.getUint16(26, true) & 16383,
          bytes.getUint16(28, true) & 16383,
        );
    }
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
  }
  throw Error("INVALID_IMAGE");
}
