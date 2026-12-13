import js from "@eslint/js";
import tseslint from "typescript-eslint";

export default [
  { ignores: ["src/schema.d.ts", "dist/**"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
];
