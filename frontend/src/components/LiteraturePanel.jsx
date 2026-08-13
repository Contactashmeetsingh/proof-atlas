import { useEffect, useState } from "react";
import {
  ArrowSquareOutIcon,
  ArrowsLeftRightIcon,
  BooksIcon,
  CaretDownIcon,
  FileTextIcon,
  MagnifyingGlassIcon,
} from "@phosphor-icons/react";

const userSourceTypes = new Set([
  "user_document",
  "user_primary_document",
  "user_primary",
  "user_reference_document",
  "user_reference",
  "reference_document",
  "reference_paper",
]);

export function sourceCategory(source) {
  const type = String(source?.source_type || "").toLowerCase();
  if (["user_document", "user_primary_document", "user_primary"].includes(type)) {
    return ["primary", "主材料"];
  }
  if (
    [
      "user_reference_document",
      "user_reference",
      "reference_document",
      "reference_paper",
    ].includes(type)
  ) {
    return ["reference", "用户参考论文"];
  }
  return ["external", "外部检索"];
}

function asList(value) {
  if (Array.isArray(value)) return value.filter(Boolean);
  return value ? [value] : [];
}

function displayText(value) {
  if (typeof value === "string") return value;
  if (!value || typeof value !== "object") return String(value || "");
  return value.summary || value.explanation || value.title || value.name || "";
}

function DetailList({ label, values }) {
  const items = asList(values).map(displayText).filter(Boolean);
  if (!items.length) return null;
  return (
    <div className="literature-detail-list">
      <strong>{label}</strong>
      <ul>
        {items.map((item, index) => (
          <li key={`${item}-${index}`}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function paperTitle(paper, index) {
  return paper.title || paper.source_name || paper.name || `参考论文 ${index + 1}`;
}

export function LiteraturePanel({
  collapsible = false,
  defaultOpen = true,
  referencePapers = [],
  referenceDocuments = [],
  resetKey = "",
  synthesis = {},
  sources = [],
  variant = "full",
}) {
  const [open, setOpen] = useState(defaultOpen);
  useEffect(() => {
    setOpen(defaultOpen);
  }, [defaultOpen, resetKey]);
  const documentsByName = new Map(
    referenceDocuments.map((item) => [
      item.source_name || item.name || item.filename,
      item,
    ]),
  );
  const papers = referencePapers.length
    ? referencePapers
    : referenceDocuments.map((item) => ({
        source_id: item.source_id || item.document_id,
        source_name: item.source_name || item.name || item.filename,
        title: item.title || item.source_name || item.name || item.filename,
        summary: item.summary || "",
        size_bytes: item.size_bytes,
        content_type: item.content_type,
      }));
  const paperNames = new Map(
    papers.map((item, index) => [
      item.source_id || item.document_id || item.source_name || item.name,
      paperTitle(item, index),
    ]),
  );
  const insightGroups = [
    ["共同主题", synthesis.common_themes],
    ["关键差异", synthesis.differences],
    ["互补连接", synthesis.complementary_connections],
    ["研究缺口", synthesis.research_gaps],
    ["候选研究方向", synthesis.candidate_directions],
  ].filter(([, value]) => asList(value).length);
  const relations = asList(synthesis.relations);
  const synthesizedRelated = asList(synthesis.related_literature);
  const fallbackRelated = sources.filter(
    (item) => !userSourceTypes.has(String(item.source_type || "")),
  );
  const relatedLiterature = synthesizedRelated.length
    ? synthesizedRelated
    : fallbackRelated;
  const hasContent =
    papers.length ||
    synthesis.overview ||
    insightGroups.length ||
    relations.length ||
    relatedLiterature.length;

  if (!hasContent) return null;
  const PanelContainer = collapsible ? "details" : "div";
  const HeaderContainer = collapsible ? "summary" : "header";

  return (
    <section
      className={`literature-panel literature-panel-${variant} ${
        collapsible ? "is-collapsible" : ""
      }`}
    >
      <PanelContainer
        className="literature-panel-container"
        onToggle={
          collapsible
            ? (event) => setOpen(event.currentTarget.open)
            : undefined
        }
        open={collapsible ? open : undefined}
      >
      <HeaderContainer className="literature-panel-header">
        <span aria-hidden="true">
          <BooksIcon size={24} weight="light" />
        </span>
        <div>
          <span className="section-kicker">参考论文综合</span>
          <h2>论文之间如何连接，又留下了什么缺口</h2>
        </div>
        <small>{papers.length} 篇用户参考论文</small>
        {collapsible && <CaretDownIcon className="literature-panel-caret" size={18} />}
      </HeaderContainer>

      <div className="literature-panel-body">
      {synthesis.overview && (
        <p className="literature-overview">{synthesis.overview}</p>
      )}

      {!!papers.length && (
        <div className="literature-paper-list">
          {papers.map((paper, index) => {
            const matchingDocument =
              documentsByName.get(paper.source_name || paper.name) || {};
            const byteSize = paper.size_bytes ?? matchingDocument.size_bytes;
            return (
              <details
                key={paper.source_id || paper.document_id || `${paperTitle(paper, index)}-${index}`}
                open={variant === "full" && index === 0}
              >
                <summary>
                  <FileTextIcon size={18} weight="light" aria-hidden="true" />
                  <span>
                    <strong>{paperTitle(paper, index)}</strong>
                    <small>
                      {paper.relation_to_main || paper.summary || "参考论文已接收，等待综合分析。"}
                    </small>
                  </span>
                  {byteSize != null && (
                    <em>{(Number(byteSize) / 1024 / 1024).toFixed(2)} MB</em>
                  )}
                </summary>
                <div className="literature-paper-detail">
                  {paper.summary && <p>{paper.summary}</p>}
                  <DetailList label="主要结果" values={paper.main_results} />
                  <DetailList label="方法" values={paper.methods} />
                  <DetailList label="假设" values={paper.assumptions} />
                  <DetailList label="局限" values={paper.limitations} />
                  <DetailList label="开放方向" values={paper.open_directions} />
                </div>
              </details>
            );
          })}
        </div>
      )}

      {!!insightGroups.length && (
        <div className="literature-insight-grid">
          {insightGroups.map(([label, value]) => (
            <article key={label}>
              <strong>{label}</strong>
              <ul>
                {asList(value).map((item, index) => (
                  <li key={`${displayText(item)}-${index}`}>{displayText(item)}</li>
                ))}
              </ul>
            </article>
          ))}
        </div>
      )}

      {!!relations.length && (
        <section className="literature-relations">
          <h3>
            <ArrowsLeftRightIcon size={18} weight="light" />
            论文间关系
          </h3>
          <ul>
            {relations.map((relation, index) => (
              <li key={`${relation.from_source_id}-${relation.to_source_id}-${index}`}>
                <header>
                  <strong>
                    {paperNames.get(relation.from_source_id) || relation.from_source_id || "论文 A"}
                    <span>→</span>
                    {paperNames.get(relation.to_source_id) || relation.to_source_id || "论文 B"}
                  </strong>
                  {relation.relation_type && <em>{relation.relation_type}</em>}
                </header>
                {relation.explanation && <p>{relation.explanation}</p>}
                {relation.evidence && <small>依据：{relation.evidence}</small>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {!!relatedLiterature.length && (
        <section className="related-literature">
          <h3>
            <MagnifyingGlassIcon size={18} weight="light" />
            检索到的相近工作
          </h3>
          <div>
            {relatedLiterature.map((item, index) => (
              <article key={item.source_id || item.url || `${item.title}-${index}`}>
                <header>
                  <strong>{item.title || `相近工作 ${index + 1}`}</strong>
                  {item.url && (
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noreferrer noopener"
                      aria-label={`打开相近工作 ${item.title || index + 1}`}
                    >
                      <ArrowSquareOutIcon size={15} />
                    </a>
                  )}
                </header>
                {item.summary && <p>{item.summary}</p>}
                {(item.relation_to_corpus || item.difference) && (
                  <small>
                    {item.relation_to_corpus || ""}
                    {item.relation_to_corpus && item.difference ? " · " : ""}
                    {item.difference || ""}
                  </small>
                )}
                {item.caveat && <em>局限：{item.caveat}</em>}
              </article>
            ))}
          </div>
        </section>
      )}
      </div>
      </PanelContainer>
    </section>
  );
}
