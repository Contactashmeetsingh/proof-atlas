import { AtomIcon } from "@phosphor-icons/react";

export function Brand() {
  return (
    <div className="brand" aria-label="Andy 数学科研助手">
      <span className="brand-mark" aria-hidden="true">
        <AtomIcon size={30} weight="light" />
      </span>
      <span>ANDY</span>
    </div>
  );
}
