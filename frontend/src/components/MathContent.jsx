import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import "katex/dist/katex.min.css";
import { normalizeMathDelimiters } from "../lib/mathText.js";

const rehypePlugins = [
  [
    rehypeKatex,
    {
      strict: "ignore",
      throwOnError: false,
    },
  ],
];

const remarkPlugins = [remarkGfm, remarkMath];

function ExternalLink({ children, href, ...props }) {
  return (
    <a href={href} rel="noreferrer" target="_blank" {...props}>
      {children}
    </a>
  );
}

export function MathContent({ value, className = "", inline = false }) {
  const source = normalizeMathDelimiters(value);
  if (!source.trim()) return null;

  const classes = ["math-content", inline ? "is-inline" : "", className]
    .filter(Boolean)
    .join(" ");
  const Wrapper = inline ? "span" : "div";
  const components = {
    a: ExternalLink,
    ...(inline
      ? {
          p: ({ children }) => <>{children}</>,
        }
      : {}),
  };

  return (
    <Wrapper className={classes}>
      <ReactMarkdown
        components={components}
        rehypePlugins={rehypePlugins}
        remarkPlugins={remarkPlugins}
        skipHtml
      >
        {source}
      </ReactMarkdown>
    </Wrapper>
  );
}

