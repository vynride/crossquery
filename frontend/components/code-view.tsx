"use client";

import Editor from "@monaco-editor/react";

export function CodeView({
  value,
  language = "sql",
  height = "150px",
}: {
  value: string;
  language?: string;
  height?: string;
}) {
  return (
    <div className="overflow-hidden rounded-md border border-white/10">
      <Editor
        height={height}
        language={language}
        value={value}
        theme="vs-dark"
        options={{
          readOnly: true,
          minimap: { enabled: false },
          fontSize: 13,
          fontFamily: "var(--font-jetbrains), monospace",
          scrollBeyondLastLine: false,
          lineNumbers: "on",
          wordWrap: "on",
          renderLineHighlight: "none",
          padding: { top: 10, bottom: 10 },
        }}
      />
    </div>
  );
}
