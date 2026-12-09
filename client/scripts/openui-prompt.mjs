// Writes the system-prompt section for the OpenUI components in
// src/openui/library.ts to autopilot/chatbot/openui_prompt.md.
// Run with `npm run openui:prompt` after changing the library.
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createParser } from "@openuidev/react-lang";
import { library, promptOptions } from "../src/openui/library.ts";

// Every example must parse cleanly, or the model learns broken syntax.
const parser = createParser(library.toJSONSchema(), library.root);
for (const example of promptOptions.examples ?? []) {
  const errors = parser.parse(example).meta.errors;
  if (errors.length) {
    console.error("Example does not parse:", errors);
    process.exit(1);
  }
}

const out = fileURLToPath(new URL("../../autopilot/chatbot/openui_prompt.md", import.meta.url));
const prompt = library.prompt(promptOptions).trim() + "\n";
writeFileSync(out, prompt);
console.log(`Wrote ${out} (${prompt.length} chars, ~${Math.round(prompt.length / 4)} tokens)`);
