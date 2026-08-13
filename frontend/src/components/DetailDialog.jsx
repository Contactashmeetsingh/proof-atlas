import { XIcon } from "@phosphor-icons/react";
import { useEffect, useRef } from "react";
import { MathContent } from "./MathContent.jsx";

export function DetailDialog({ detail, onClose }) {
  const closeButtonRef = useRef(null);

  useEffect(() => {
    if (!detail) return undefined;
    const handleKeyDown = (event) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handleKeyDown);
    closeButtonRef.current?.focus();
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [detail, onClose]);

  if (!detail) return null;

  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="detail-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="detail-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <div>
            <span className="eyebrow">{detail.eyebrow || "研究详情"}</span>
            <h2 id="detail-title">
              <MathContent inline value={detail.title} />
            </h2>
          </div>
          <button ref={closeButtonRef} type="button" onClick={onClose} aria-label="关闭详情">
            <XIcon size={21} />
          </button>
        </header>
        <div className="dialog-content">
          <MathContent value={detail.body} />
        </div>
      </section>
    </div>
  );
}
