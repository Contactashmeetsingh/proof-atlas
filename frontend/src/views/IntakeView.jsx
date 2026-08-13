import { useRef, useState } from "react";
import {
  BooksIcon,
  CaretDownIcon,
  CheckCircleIcon,
  FileTextIcon,
  GitBranchIcon,
  MagnifyingGlassIcon,
  PlusIcon,
  QuestionIcon,
  ScalesIcon,
  UploadSimpleIcon,
  XIcon,
} from "@phosphor-icons/react";
import { PROOF_STRATEGY_OPTIONS } from "../lib/proofStrategy.js";
import { TARGET_QUESTION_DIFFICULTY_OPTIONS } from "../lib/questionDesign.js";

const acceptedTypes = ".pdf,.md,.txt,.tex,.csv,.json";
const acceptedSuffixes = new Set(acceptedTypes.split(","));
const maxReferenceFiles = 8;
const maxFileBytes = 25 * 1024 * 1024;
const maxUploadBytes = 64 * 1024 * 1024;

function fileIdentity(file) {
  return `${file.name}\u0000${file.size}\u0000${file.lastModified}`;
}

function fileSuffix(file) {
  const dotIndex = file.name.lastIndexOf(".");
  return dotIndex >= 0 ? file.name.slice(dotIndex).toLowerCase() : "";
}

function formatBytes(bytes) {
  if (!bytes) return "0 KB";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

export function IntakeView({ submitting, error, onSubmit }) {
  const primaryInputRef = useRef(null);
  const referenceInputRef = useRef(null);
  const [mode, setMode] = useState("paper");
  const [problem, setProblem] = useState("");
  const [answer, setAnswer] = useState("");
  const [researchInstructions, setResearchInstructions] = useState("");
  const [questionDirectionPrompt, setQuestionDirectionPrompt] = useState("");
  const [targetQuestionDifficulty, setTargetQuestionDifficulty] =
    useState("research");
  const [proofStrategy, setProofStrategy] = useState("dag");
  const [project, setProject] = useState("general");
  const [maxSimplifications, setMaxSimplifications] = useState(2);
  const [interactiveScoreReview, setInteractiveScoreReview] = useState(false);
  const [primaryFile, setPrimaryFile] = useState(null);
  const [referenceFiles, setReferenceFiles] = useState([]);
  const [primaryDragging, setPrimaryDragging] = useState(false);
  const [referenceDragging, setReferenceDragging] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [showAnswer, setShowAnswer] = useState(false);
  const [showSettings, setShowSettings] = useState(false);

  const referenceBytes = referenceFiles.reduce((total, item) => total + item.size, 0);
  const totalUploadBytes = referenceBytes + (primaryFile?.size || 0);

  const validateFile = (nextFile) => {
    if (!acceptedSuffixes.has(fileSuffix(nextFile))) {
      return `${nextFile.name} 的格式不受支持。`;
    }
    if (nextFile.size > maxFileBytes) {
      return `${nextFile.name} 超过单篇 25 MB 限制。`;
    }
    return "";
  };

  const selectPrimaryFile = (nextFile, selectedCount = 1) => {
    if (!nextFile) return;
    const validationError = validateFile(nextFile);
    if (validationError) {
      setUploadError(validationError);
      return;
    }
    if (nextFile.size + referenceBytes > maxUploadBytes) {
      setUploadError(`${nextFile.name} 会使全部上传材料超过 64 MB。`);
      return;
    }
    setPrimaryFile(nextFile);
    setUploadError(
      selectedCount > 1 ? "主论文/问题材料最多 1 份，其余文件未加入。" : "",
    );
  };

  const addReferenceFiles = (nextFiles) => {
    const candidates = Array.from(nextFiles || []);
    if (!candidates.length) return;

    const identities = new Set(referenceFiles.map(fileIdentity));
    const accepted = [...referenceFiles];
    const messages = [];
    let nextTotalBytes = totalUploadBytes;

    for (const nextFile of candidates) {
      const identity = fileIdentity(nextFile);
      if (identities.has(identity)) {
        messages.push(`${nextFile.name} 已在参考论文集中。`);
        continue;
      }
      const validationError = validateFile(nextFile);
      if (validationError) {
        messages.push(validationError);
        continue;
      }
      if (accepted.length >= maxReferenceFiles) {
        messages.push(`参考论文最多 ${maxReferenceFiles} 篇。`);
        break;
      }
      if (nextTotalBytes + nextFile.size > maxUploadBytes) {
        messages.push(`${nextFile.name} 会使全部上传材料超过 64 MB。`);
        continue;
      }
      accepted.push(nextFile);
      identities.add(identity);
      nextTotalBytes += nextFile.size;
    }

    setReferenceFiles(accepted);
    setUploadError(messages.join(" "));
  };

  const removeReferenceFile = (targetFile) => {
    const targetIdentity = fileIdentity(targetFile);
    setReferenceFiles((items) =>
      items.filter((item) => fileIdentity(item) !== targetIdentity),
    );
    setUploadError("");
  };

  const handleSubmit = (event) => {
    event.preventDefault();
    onSubmit({
      mode,
      problem,
      answer,
      researchInstructions,
      questionDirectionPrompt,
      targetQuestionDifficulty,
      proofStrategy,
      project,
      maxSimplifications,
      interactiveScoreReview,
      primaryFile,
      referenceFiles,
    });
  };

  return (
    <main className="view intake-view">
      <div className="intake-heading">
        <span className="eyebrow">数学科研工作台</span>
        <h1>今天想研究什么？</h1>
        <p>提供一篇带答案的论文，或直接提出一个尚未解决的问题。</p>
      </div>

      <form className="intake-card" onSubmit={handleSubmit}>
        <div className="mode-tabs" role="tablist" aria-label="输入模式">
          <button
            className={mode === "paper" ? "is-active" : ""}
            type="button"
            role="tab"
            aria-selected={mode === "paper"}
            onClick={() => setMode("paper")}
          >
            <FileTextIcon size={24} weight="light" />
            <span>
              <strong>论文（含答案）</strong>
              <small>Andy 将先独立核验答案</small>
            </span>
          </button>
          <button
            className={mode === "open" ? "is-active" : ""}
            type="button"
            role="tab"
            aria-selected={mode === "open"}
            onClick={() => setMode("open")}
          >
            <QuestionIcon size={24} weight="light" />
            <span>
              <strong>开放问题</strong>
              <small>Andy 将检索、求解并核验</small>
            </span>
          </button>
        </div>

        <input
          ref={primaryInputRef}
          className="visually-hidden"
          type="file"
          accept={acceptedTypes}
          disabled={submitting}
          aria-label={mode === "paper" ? "选择主论文" : "选择问题材料"}
          onChange={(event) => {
            selectPrimaryFile(event.target.files?.[0], event.target.files?.length || 0);
            event.target.value = "";
          }}
        />
        <button
          className={`upload-zone ${primaryDragging ? "is-dragging" : ""} ${
            primaryFile ? "has-file" : ""
          }`}
          type="button"
          disabled={submitting}
          aria-describedby="primary-upload-help"
          onClick={() => primaryInputRef.current?.click()}
          onDragEnter={(event) => {
            event.preventDefault();
            if (submitting) return;
            setPrimaryDragging(true);
          }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={() => setPrimaryDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setPrimaryDragging(false);
            if (submitting) return;
            selectPrimaryFile(
              event.dataTransfer.files?.[0],
              event.dataTransfer.files?.length || 0,
            );
          }}
        >
          <span className="upload-zone-kicker">
            {mode === "paper" ? "主论文 · 最多 1 份" : "问题材料 · 可选"}
          </span>
          <UploadSimpleIcon size={36} weight="light" />
          <strong>
            {primaryFile
              ? primaryFile.name
              : mode === "paper"
                ? "上传含待核验答案的主论文"
                : "上传包含问题陈述的材料"}
          </strong>
          <span id="primary-upload-help">
            {primaryFile
              ? `${formatBytes(primaryFile.size)} · 点击可更换文件`
              : "支持 PDF / MD / TXT / TEX / CSV / JSON，单份不超过 25 MB"}
          </span>
        </button>

        <section
          className={`reference-upload ${referenceDragging ? "is-dragging" : ""} ${
            submitting ? "is-disabled" : ""
          }`}
          aria-labelledby="reference-upload-title"
          aria-disabled={submitting}
          onDragEnter={(event) => {
            event.preventDefault();
            if (submitting) return;
            setReferenceDragging(true);
          }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={() => setReferenceDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setReferenceDragging(false);
            if (submitting) return;
            addReferenceFiles(event.dataTransfer.files);
          }}
        >
          <input
            ref={referenceInputRef}
            className="visually-hidden"
            type="file"
            accept={acceptedTypes}
            multiple
            disabled={submitting}
            aria-label="选择参考论文"
            onChange={(event) => {
              addReferenceFiles(event.target.files);
              event.target.value = "";
            }}
          />
          <header className="reference-upload-header">
            <span className="reference-upload-icon" aria-hidden="true">
              <BooksIcon size={22} weight="light" />
            </span>
            <div>
              <strong id="reference-upload-title">参考论文集（可选）</strong>
              <p>用于文献比较、新问题生成与评分，不参与主问题答案核验。</p>
            </div>
            <button
              className="reference-add-button"
              type="button"
              disabled={submitting || referenceFiles.length >= maxReferenceFiles}
              onClick={() => referenceInputRef.current?.click()}
            >
              <PlusIcon size={16} />
              添加论文
            </button>
          </header>

          {referenceFiles.length ? (
            <ul className="reference-file-list">
              {referenceFiles.map((item) => (
                <li key={fileIdentity(item)}>
                  <FileTextIcon size={18} weight="light" aria-hidden="true" />
                  <span>
                    <strong title={item.name}>{item.name}</strong>
                    <small>{formatBytes(item.size)}</small>
                  </span>
                  <button
                    type="button"
                    disabled={submitting}
                    aria-label={`移除参考论文 ${item.name}`}
                    onClick={() => removeReferenceFile(item)}
                  >
                    <XIcon size={16} />
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <button
              className="reference-empty-action"
              type="button"
              disabled={submitting}
              onClick={() => referenceInputRef.current?.click()}
            >
              可一次多选，或将多篇论文拖到这里
            </button>
          )}

          <footer className="reference-upload-footer">
            <span aria-live="polite">
              {referenceFiles.length}/{maxReferenceFiles} 篇参考论文 · 全部材料{" "}
              {formatBytes(totalUploadBytes)} / 64 MB
            </span>
            {uploadError && (
              <strong className="upload-error" role="alert">
                {uploadError}
              </strong>
            )}
          </footer>
        </section>

        <label className="field-label" htmlFor="problem">
          {mode === "paper" ? "也可以补充论文中的数学问题" : "输入你的数学问题"}
        </label>
        <textarea
          id="problem"
          value={problem}
          onChange={(event) => setProblem(event.target.value)}
          placeholder={
            mode === "paper"
              ? "若论文包含多个问题，请在这里指定需要 Andy 研究的那个问题…"
              : "描述问题、已知条件、目标，以及你已经尝试过的方法…"
          }
        />

        <div className="research-prompt-field">
          <label className="field-label" htmlFor="research-instructions">
            原题研究要求 / Prompt（可选）
          </label>
          <textarea
            id="research-instructions"
            className="research-prompt"
            value={researchInstructions}
            maxLength={20000}
            onChange={(event) => setResearchInstructions(event.target.value)}
            placeholder="例如：原题优先尝试谱方法；逐项核对边界情形；不要依赖未经核验的数值实验……"
          />
          <p className="research-prompt-help">
            只用于原问题求解与答案核验；不会用于决定后续生成什么新问题。
          </p>
        </div>

        {mode === "paper" && (
          <div className="optional-answer">
            <button type="button" onClick={() => setShowAnswer((value) => !value)}>
              <CaretDownIcon className={showAnswer ? "is-open" : ""} size={16} />
              答案不在文件中？手动补充
            </button>
            {showAnswer && (
              <textarea
                aria-label="手动补充答案"
                value={answer}
                onChange={(event) => setAnswer(event.target.value)}
                placeholder="粘贴需要 Andy 核验的答案或证明…"
              />
            )}
          </div>
        )}

        <section
          className="question-design-settings"
          aria-labelledby="question-design-title"
        >
          <header>
            <span className="section-kicker">新问题阶段</span>
            <h2 id="question-design-title">设置 Andy 的选题方向与目标难度</h2>
            <p>以下设置只从新问题生成开始生效，不会进入原问题的求解或答案核验。</p>
          </header>

          <div className="question-direction-field">
            <label className="field-label" htmlFor="question-direction-prompt">
              生成问题的方向 / Prompt（可选）
            </label>
            <textarea
              id="question-direction-prompt"
              className="question-direction-prompt"
              value={questionDirectionPrompt}
              maxLength={20000}
              disabled={submitting}
              onChange={(event) => setQuestionDirectionPrompt(event.target.value)}
              placeholder="例如：从原题的参数推广出发，关注整数解存在性；生成一个只有单一核心结论、可形成独立定理的问题……"
            />
            <p className="research-prompt-help">
              该 Prompt 用于新问题的生成、评分与定向修改，并与原题研究要求严格分开。
            </p>
          </div>

          <fieldset className="question-difficulty-selector" disabled={submitting}>
            <legend>新问题难度</legend>
            <p>
              难度只调整选题目标和资源预算；简单、标准、研究级都会保留完整正确性核验。
            </p>
            <div>
              {TARGET_QUESTION_DIFFICULTY_OPTIONS.map((option) => {
                const selected = targetQuestionDifficulty === option.value;
                const DifficultyIcon =
                  option.value === "simple"
                    ? CheckCircleIcon
                    : option.value === "standard"
                      ? ScalesIcon
                      : MagnifyingGlassIcon;
                return (
                  <label className={selected ? "is-selected" : ""} key={option.value}>
                    <input
                      type="radio"
                      name="target-question-difficulty"
                      value={option.value}
                      checked={selected}
                      onChange={(event) =>
                        setTargetQuestionDifficulty(event.target.value)
                      }
                    />
                    <DifficultyIcon
                      size={20}
                      weight={selected ? "fill" : "light"}
                      aria-hidden="true"
                    />
                    <span>
                      <strong>{option.label}</strong>
                      <small>{option.description}</small>
                    </span>
                    <em>{option.value === "research" ? "默认" : option.budgetLabel}</em>
                  </label>
                );
              })}
            </div>
          </fieldset>
        </section>

        <fieldset className="proof-strategy-selector" disabled={submitting}>
          <legend>证明模式</legend>
          <p>
            仅控制新研究问题的证明方式，不影响“论文 / 开放问题”输入类型。
          </p>
          <div>
            {PROOF_STRATEGY_OPTIONS.map((option) => {
              const selected = proofStrategy === option.value;
              const StrategyIcon =
                option.value === "deep_research"
                  ? MagnifyingGlassIcon
                  : GitBranchIcon;
              return (
                <label
                  className={selected ? "is-selected" : ""}
                  key={option.value}
                >
                  <input
                    type="radio"
                    name="proof-strategy"
                    value={option.value}
                    checked={selected}
                    onChange={(event) => setProofStrategy(event.target.value)}
                  />
                  <StrategyIcon size={20} weight={selected ? "fill" : "light"} />
                  <span>
                    <strong>{option.label}</strong>
                    <small>{option.description}</small>
                  </span>
                  {option.value === "dag" && <em>默认</em>}
                </label>
              );
            })}
          </div>
        </fieldset>

        <div className="intake-actions">
          <button
            className="settings-toggle"
            type="button"
            onClick={() => setShowSettings((value) => !value)}
          >
            研究设置
            <CaretDownIcon className={showSettings ? "is-open" : ""} size={16} />
          </button>
          <button
            className="gold-button start-button"
            type="submit"
            disabled={submitting || (!problem.trim() && !primaryFile)}
          >
            {submitting ? "正在上传并解析…" : "开始研究"}
          </button>
        </div>

        {showSettings && (
          <div className="research-settings">
            <label>
              项目标识
              <input value={project} onChange={(event) => setProject(event.target.value)} />
            </label>
            <label>
              最多降阶次数
              <select
                value={maxSimplifications}
                onChange={(event) => setMaxSimplifications(Number(event.target.value))}
              >
                {[0, 1, 2, 3, 4, 5].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <label className="score-review-setting">
              <input
                type="checkbox"
                checked={interactiveScoreReview}
                onChange={(event) => setInteractiveScoreReview(event.target.checked)}
              />
              <span>
                <strong>评分后暂停，等待人工确认</strong>
                <small>默认关闭；关闭时 Andy 自动选择通过门禁且总分最高的问题继续证明。</small>
              </span>
            </label>
          </div>
        )}

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </main>
  );
}
