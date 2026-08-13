import fs from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath, pathToFileURL } from "node:url";
import rehypeKatex from "rehype-katex";
import rehypeStringify from "rehype-stringify";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkParse from "remark-parse";
import remarkRehype from "remark-rehype";
import { unified } from "unified";
import { normalizeMathDelimiters } from "../src/lib/mathText.js";

const scriptDirectory = path.dirname(fileURLToPath(import.meta.url));
const frontendDirectory = path.resolve(scriptDirectory, "..");
const katexDirectory = path.join(frontendDirectory, "node_modules", "katex", "dist");

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function readInput() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

function blockKatexDisplays() {
  return (tree) => {
    const visit = (node) => {
      if (
        node?.type === "element" &&
        node.tagName === "span" &&
        Array.isArray(node.properties?.className) &&
        node.properties.className.includes("katex-display")
      ) {
        node.tagName = "div";
      }
      for (const child of node?.children || []) visit(child);
    };
    visit(tree);
  };
}

async function main() {
  const payload = await readInput();
  const rendered = await unified()
    .use(remarkParse)
    .use(remarkGfm)
    .use(remarkMath)
    .use(remarkRehype)
    .use(rehypeKatex, { strict: "ignore", throwOnError: false })
    .use(blockKatexDisplays)
    .use(rehypeStringify)
    .process(normalizeMathDelimiters(payload.markdown));

  const fontDirectoryUrl = pathToFileURL(path.join(katexDirectory, "fonts")).href;
  const katexCss = (await fs.readFile(path.join(katexDirectory, "katex.min.css"), "utf8"))
    .replaceAll("url(fonts/", `url(${fontDirectoryUrl}/`);
  const title = escapeHtml(payload.title || "Andy 数学研究报告");
  const footer = escapeHtml(payload.footer || "Andy · 可追溯数学研究报告");

  process.stdout.write(`<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>${title}</title>
  <style>${katexCss}</style>
  <style>
    @page { size: A4; margin: 18mm 17mm 20mm; }
    * { box-sizing: border-box; }
    html { color: #252018; font-family: "Microsoft YaHei", "Noto Sans CJK SC", sans-serif; }
    body { font-size: 10.5pt; line-height: 1.72; margin: 0; overflow-wrap: anywhere; }
    h1, h2, h3, h4 { color: #4e3815; font-family: "Microsoft YaHei", sans-serif; line-height: 1.38; page-break-after: avoid; }
    h1 { border-bottom: 1px solid #b3914d; font-size: 21pt; margin: 0 0 9mm; padding-bottom: 5mm; text-align: center; }
    h2 { border-bottom: 1px solid #ddd0b2; font-size: 15pt; margin: 8mm 0 4mm; padding-bottom: 2mm; }
    h3 { font-size: 12.5pt; margin: 6mm 0 3mm; }
    h4 { font-size: 11pt; margin: 4mm 0 2mm; }
    p { margin: 0 0 3.2mm; }
    ul, ol { margin: 0 0 3.5mm; padding-left: 7mm; }
    li { margin-bottom: 1.5mm; }
    blockquote { border-left: 2px solid #b3914d; color: #5d5343; margin: 4mm 0; padding: 2mm 4mm; }
    code { background: #f4efe4; border-radius: 2px; font-family: Consolas, monospace; font-size: 0.9em; padding: 0.2em 0.35em; }
    pre { background: #f7f3e9; border: 1px solid #d7c9a9; border-radius: 4px; font: 8.5pt/1.5 Consolas, monospace; padding: 3mm; white-space: pre-wrap; }
    pre code { background: transparent; padding: 0; }
    table { border-collapse: collapse; font-size: 9pt; margin: 4mm 0; width: 100%; }
    th, td { border: 1px solid #d7c9a9; padding: 1.8mm 2.2mm; text-align: left; vertical-align: top; }
    th { background: #f3ecdc; color: #4e3815; }
    hr { border: 0; border-top: 1px solid #d7c9a9; margin: 6mm 0; }
    a { color: #6c4d17; }
    .katex { font-size: 1em; }
    .katex-display { break-inside: avoid-page; display: inline-block; margin: 3mm 0 4mm; overflow: visible; page-break-inside: avoid; vertical-align: top; width: 100%; }
    .katex-display > .katex { font-size: 0.91em; max-width: 100%; text-align: center; }
    .print-footer { border-top: 0.3mm solid #d6c7a6; color: #756a57; font-size: 7.5pt; margin-top: 8mm; padding-top: 2mm; }
  </style>
</head>
<body>
  ${String(rendered)}
  <footer class="print-footer">${footer}</footer>
</body>
</html>`);
}

main().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
