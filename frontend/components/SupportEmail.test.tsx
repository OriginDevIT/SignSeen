// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";

import SupportEmail from "./SupportEmail";

describe("SupportEmail (#456)", () => {
  it("wraps the plain address in email_off markers", () => {
    const html = renderToString(<SupportEmail />);
    expect(html).toContain(
      "<!--email_off-->hello@support.getsignseen.com<!--/email_off-->",
    );
  });

  it("wraps the whole mailto anchor in email_off markers", () => {
    const html = renderToString(<SupportEmail link />);
    expect(html).toContain(
      '<!--email_off--><a href="mailto:hello@support.getsignseen.com">hello@support.getsignseen.com</a><!--/email_off-->',
    );
  });
});
