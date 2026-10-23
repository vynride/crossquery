"use client";

function renderCell(value: unknown) {
  if (value === null || value === undefined)
    return <span className="text-muted">—</span>;
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function DataTable({
  columns,
  rows,
  columnSources = {},
}: {
  columns: string[];
  rows: Record<string, unknown>[];
  columnSources?: Record<string, string[]>;
}) {
  if (!columns.length) {
    return <p className="text-sm text-steel">No columns returned.</p>;
  }
  return (
    <div className="max-h-[520px] overflow-auto rounded-md border border-hairline-soft">
      <table className="w-full border-collapse text-sm">
        <thead className="sticky top-0 z-10">
          <tr className="bg-cream text-left">
            {columns.map((column) => (
              <th
                key={column}
                className="whitespace-nowrap border-b border-beige-deep px-3 py-2 font-medium text-ink"
              >
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr
              key={index}
              className={index % 2 === 0 ? "bg-canvas" : "bg-surface"}
            >
              {columns.map((column) => (
                <td
                  key={column}
                  className="max-w-xs truncate border-b border-hairline-soft px-3 py-2 text-charcoal"
                  title={`${String(row[column] ?? "")} — Source: ${(columnSources[column] ?? []).join(", ") || "unknown"}`}
                >
                  <span>{renderCell(row[column])}</span>
                  {columnSources[column]?.length ? (
                    <span className="ml-2 text-[10px] text-stone">{columnSources[column].join(", ")}</span>
                  ) : null}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && (
        <p className="px-3 py-6 text-center text-sm text-steel">
          No rows returned.
        </p>
      )}
    </div>
  );
}
