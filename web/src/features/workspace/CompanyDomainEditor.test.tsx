// The logo domain in the job details: what it says, and how a correction is saved.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { apiError } from "@/test/fixtures";

import { CompanyDomainEditor, domainSummary } from "./CompanyDomainEditor";
import { callsTo, JOB_ID, makeJob, PATHS, renderSignedIn, serveApi } from "./testing";

describe("domainSummary", () => {
  it("names the domain and where it came from, or says initials are shown", () => {
    expect(domainSummary("wellenreiter.de", "posting")).toBe(
      "wellenreiter.de, from the posting link",
    );
    expect(domainSummary("kontor.de", "user")).toBe("kontor.de, you entered it");
    expect(domainSummary("acme.com", "greenhouse")).toBe("acme.com, from the Greenhouse job link");
    expect(domainSummary(null, null)).toBe("None found (initials)");
    expect(domainSummary("", "user")).toBe("None, by your choice (initials)");
  });
});

describe("CompanyDomainEditor", () => {
  const updated = () => ({ job: makeJob(), warnings: [] });

  it("saves a corrected domain", async () => {
    const calls = serveApi({ [`PATCH ${PATHS.job}`]: updated });
    renderSignedIn(
      <CompanyDomainEditor
        jobId={JOB_ID}
        job={makeJob({ company_domain: "jobs.example.com", company_domain_source: "posting" })}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Edit the logo domain" }));
    const field = await screen.findByRole("textbox", { name: "Employer's web domain" });
    await userEvent.clear(field);
    await userEvent.type(field, "lumen-health.de");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PATCH", PATHS.job)).toHaveLength(1));
    expect(callsTo(calls, "PATCH", PATHS.job)[0]?.body).toEqual({
      company_domain: "lumen-health.de",
    });
  });

  it("shows the server's reason when the domain is refused", async () => {
    serveApi({
      [`PATCH ${PATHS.job}`]: () => {
        throw apiError(422, {
          code: "invalid_input",
          fields: { company_domain: "Enter the employer's domain only, like acme.com." },
        });
      },
    });
    renderSignedIn(<CompanyDomainEditor jobId={JOB_ID} job={makeJob()} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit the logo domain" }));
    await userEvent.type(
      await screen.findByRole("textbox", { name: "Employer's web domain" }),
      "https://acme.com/jobs",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/like acme\.com/)).toBeInTheDocument();
  });

  it("goes back to the automatic domain only when the user had set one", async () => {
    const calls = serveApi({ [`PATCH ${PATHS.job}`]: updated });
    renderSignedIn(
      <CompanyDomainEditor
        jobId={JOB_ID}
        job={makeJob({ company_domain: "kontor.de", company_domain_source: "user" })}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Edit the logo domain" }));
    await userEvent.click(await screen.findByRole("button", { name: "Find it automatically" }));
    await waitFor(() => expect(callsTo(calls, "PATCH", PATHS.job)).toHaveLength(1));
    expect(callsTo(calls, "PATCH", PATHS.job)[0]?.body).toEqual({ company_domain: null });
  });
});
