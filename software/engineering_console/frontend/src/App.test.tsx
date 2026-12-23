import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { App } from "./App";
import { StatusIndicator } from "./components/StatusIndicator";

describe("frontend foundation", () => {
  it("does not assume a session state before the initial read", () => {
    const markup = renderToStaticMarkup(<App />);
    expect(markup).toContain("Reading session");
    expect(markup).toContain("disabled");
  });

  it("renders a status indicator from its props", () => {
    const markup = renderToStaticMarkup(
      <StatusIndicator label="Ready" tone="ready" />,
    );
    expect(markup).toContain("Ready");
    expect(markup).toContain("status-indicator--ready");
  });
});
