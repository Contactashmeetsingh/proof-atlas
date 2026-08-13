const FENCED_CODE_PATTERN = /(```[\s\S]*?```|~~~[\s\S]*?~~~)/g;
const INLINE_CODE_PATTERN = /(`+[^`]*?`+)/g;

function normalizeTextMath(value) {
  // Model-produced Markdown occasionally writes `\\\\]` or `\\\\)` at the
  // closing delimiter. The first slash is an unintended TeX line break and
  // would make KaTeX reject an otherwise valid formula.
  const protectedMath = [];
  const protect = (rendered) => {
    const index = protectedMath.push(rendered) - 1;
    return "\u0000ANDY_MATH_" + index + "\u0000";
  };
  const normalized = value
    .replace(/\\\\(?=[\])])/g, "\\")
    // Protect already-delimited dollar math before looking for bare TeX
    // environments. This prevents nested display-math blocks.
    .replace(/\$\$[\s\S]*?\$\$|\$(?!\$)[^$\n]*?\$/g, (math) => protect(math))
    .replace(/\\\[([\s\S]*?)\\\]/g, (_match, expression) =>
      protect("\n\n$$\n" + expression.trim() + "\n$$\n\n"),
    )
    .replace(/\\\(([\s\S]*?)\\\)/g, (_match, expression) =>
      protect("$" + expression.trim() + "$"),
    )
    // Some persisted model answers use a complete TeX environment directly
    // in prose without delimiters. Incomplete environments remain visible for
    // audit instead of being silently changed.
    .replace(
      /\\begin\{(align\*?|aligned|gather\*?|gathered|equation\*?|multline\*?|cases|matrix|pmatrix|bmatrix|vmatrix|Vmatrix)\}([\s\S]*?)\\end\{\1\}/g,
      (_match, environment, expression) =>
        "\n\n$$\n\\begin{" +
        environment +
        "}" +
        expression +
        "\\end{" +
        environment +
        "}\n$$\n\n",
    );

  return normalized.replace(
    /\u0000ANDY_MATH_(\d+)\u0000/g,
    (_match, index) => protectedMath[Number(index)] || "",
  );
}

/**
 * remark-math understands dollar delimiters. Andy's persisted research text
 * also contains LaTeX's \\(...\\) and \\[...\\] forms, so normalize only prose
 * regions while leaving fenced and inline code untouched.
 */
export function normalizeMathDelimiters(value) {
  return String(value || "")
    .split(FENCED_CODE_PATTERN)
    .map((fencedPart, fencedIndex) => {
      if (fencedIndex % 2 === 1) return fencedPart;
      return fencedPart
        .split(INLINE_CODE_PATTERN)
        .map((part, inlineIndex) =>
          inlineIndex % 2 === 1 ? part : normalizeTextMath(part),
        )
        .join("");
    })
    .join("");
}
