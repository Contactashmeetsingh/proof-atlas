import {
  CheckCircleIcon,
  FilePdfIcon,
  TranslateIcon,
  WarningIcon,
} from "@phosphor-icons/react";

function pageRangeLabel(ranges = []) {
  return ranges
    .map((item) => {
      const start = item?.start_page;
      const end = item?.end_page;
      if (!start && !end) return "";
      return start === end ? `第 ${start} 页` : `第 ${start}-${end} 页`;
    })
    .filter(Boolean)
    .join("、");
}

export function AnswerSourceCard({ initial = {}, sourceName = "" }) {
  const extraction = initial.answer_extraction || {};
  const isPdfAnswer = initial.answer_origin === "pdf_source";
  if (!isPdfAnswer && !extraction.source_name) return null;

  const complete = extraction.complete === true || initial.extraction_complete === true;
  const ranges = extraction.page_ranges || initial.source_page_ranges || [];
  const pages = pageRangeLabel(ranges) || "页码尚未确认";
  const translated =
    extraction.translation_performed === true || initial.translation_performed === true;
  const failure =
    extraction.failure_reason || initial.extraction_failure_reason || "";

  return (
    <section className={`answer-source-card ${complete ? "is-complete" : "is-incomplete"}`}>
      <FilePdfIcon size={22} weight="light" />
      <div>
        <span>论文答案来源</span>
        <strong>{extraction.source_name || sourceName || "用户上传的 PDF"}</strong>
        <p>{pages}</p>
        {failure && <small>{failure}</small>}
      </div>
      <div className="answer-source-badges">
        <em>
          {complete ? (
            <CheckCircleIcon size={16} weight="fill" />
          ) : (
            <WarningIcon size={16} weight="fill" />
          )}
          {complete ? "完整性已确认" : "提取尚不完整"}
        </em>
        <em>
          <TranslateIcon size={16} />
          {translated ? "已忠实翻译为中文" : "原文无需翻译"}
        </em>
      </div>
    </section>
  );
}
