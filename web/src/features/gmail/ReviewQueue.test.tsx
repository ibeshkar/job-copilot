import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { apiError } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

import { ReviewQueue } from "./ReviewQueue";
import {
  makeBoard,
  makeCard,
  makeReviewItem,
  mockApi,
  P,
  type CallInit,
  type Routes,
} from "./test-utils";

const CARDS = [
  makeCard({ id: 4, title: "Backend Engineer", company: "Falkenberg Systems", status: "applied" }),
  makeCard({ id: 5, title: "Platform Engineer", company: "Falkenberg Systems", status: "applied" }),
  makeCard({ id: 6, title: "Data Analyst", company: "Tidewater Labs", status: "rejected" }),
];

/** A queue with one item; a resolved item leaves the server's list. */
function queueRoutes(item = makeReviewItem()): Routes {
  const routes: Routes = {
    GET: {
      [P.review]: { items: [item], open_count: 1 },
      [P.board]: makeBoard(CARDS),
    },
    POST: {},
  };
  const resolve = () => {
    routes.GET![P.review] = { items: [], open_count: 0 };
  };
  routes.POST![P.accept] = (init: CallInit) => {
    resolve();
    const body = init.body as { job_id?: number; create_card?: boolean };
    return {
      item: { ...item, status: "confirmed" },
      job_id: body.job_id ?? 9,
      card_created: Boolean(body.create_card),
      moved: true,
      from_status: "applied",
      to_status: "interview",
      event_id: 10,
      message: "Card moved to interview.",
    };
  };
  routes.POST![P.reject] = () => {
    resolve();
    return { ...item, status: "dismissed" };
  };
  return routes;
}

const linkButton = () => screen.getByRole("button", { name: /^Link message to card:/ });

describe("<ReviewQueue>", () => {
  it("shows an uncertain message with its evidence and why it is uncertain", async () => {
    mockApi(queueRoutes());
    renderWithProviders(<ReviewQueue />);

    const item = await screen.findByTestId("gmail-review-item");
    expect(screen.getByTestId("gmail-review-count")).toHaveTextContent("1 waiting");
    expect(within(item).getByText("Ihre Bewerbung bei Falkenberg Systems")).toBeVisible();
    expect(within(item).getByText("falkenberg-systems.example")).toBeVisible();
    expect(within(item).getByTestId("gmail-review-reason")).toHaveTextContent(
      "2 cards at this employer fit",
    );
    expect(within(item).getByText("body: zu einem ersten gespräch einladen")).toBeVisible();
    expect(within(item).getByText("Would confirm")).toBeVisible();
    expect(within(item).getByText("Interview")).toBeVisible();
    // The candidate cards, any other card, a new card, or dismiss.
    expect(
      within(item).getByRole("radio", { name: /Platform Engineer — Falkenberg Systems/ }),
    ).toBeVisible();
    expect(
      within(item).getByRole("radio", { name: /Backend Engineer — Falkenberg Systems/ }),
    ).toBeVisible();
    expect(within(item).getByRole("radio", { name: "Another card on the board" })).toBeVisible();
    expect(within(item).getByRole("radio", { name: "None yet: create a new card" })).toBeVisible();
    expect(
      within(item).getByRole("button", {
        name: "Dismiss message: Ihre Bewerbung bei Falkenberg Systems",
      }),
    ).toBeEnabled();
    expect(linkButton()).toBeDisabled();
  });

  it("links the message to a suggested card; the item leaves the queue", async () => {
    const user = userEvent.setup();
    const api = mockApi(queueRoutes());
    renderWithProviders(<ReviewQueue />);
    await screen.findByTestId("gmail-review-item");

    await user.click(screen.getByRole("radio", { name: /Backend Engineer — Falkenberg Systems/ }));
    await user.click(linkButton());

    await waitFor(() => expect(screen.queryByTestId("gmail-review-item")).not.toBeInTheDocument());
    const [call] = api.to("POST", P.accept);
    expect(call?.init.params?.path).toEqual({ item_id: 1 });
    expect(call?.init.body).toMatchObject({ job_id: 4, create_card: false });
    expect(screen.getByTestId("gmail-review-outcome")).toHaveTextContent(
      "The message was linked. Card moved to interview.",
    );
    expect(screen.getByTestId("gmail-review-empty")).toBeVisible();
    expect(screen.getByTestId("gmail-review-count")).toHaveTextContent("0 waiting");
  });

  it("links the message to another card picked from the board", async () => {
    const user = userEvent.setup();
    const api = mockApi(queueRoutes());
    renderWithProviders(<ReviewQueue />);
    await screen.findByTestId("gmail-review-item");

    await user.click(screen.getByRole("radio", { name: "Another card on the board" }));
    const select = screen.getByRole("combobox", { name: "Card" });
    // Only cards that were not suggested already.
    expect(
      within(select)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Choose a card", "Data Analyst — Tidewater Labs (Rejected)"]);
    expect(linkButton()).toBeDisabled();
    await user.selectOptions(select, "6");
    await user.click(linkButton());

    await waitFor(() => expect(api.to("POST", P.accept)).toHaveLength(1));
    expect(api.to("POST", P.accept)[0]?.init.body).toMatchObject({ job_id: 6, create_card: false });
  });

  it("creates a new card with the title and company prefilled from the email, editable", async () => {
    const user = userEvent.setup();
    const item = makeReviewItem();
    item.message.role = "Site Reliability Engineer";
    const api = mockApi(queueRoutes(item));
    renderWithProviders(<ReviewQueue />);
    await screen.findByTestId("gmail-review-item");

    await user.click(screen.getByRole("radio", { name: "None yet: create a new card" }));
    const title = screen.getByRole("textbox", { name: "Job title" });
    const company = screen.getByRole("textbox", { name: "Company" });
    expect(title).toHaveValue("Site Reliability Engineer");
    expect(company).toHaveValue("Falkenberg Systems");
    await user.clear(title);
    const create = screen.getByRole("button", { name: /^Create card and link message:/ });
    expect(create).toBeDisabled();
    await user.type(title, "SRE (m/w/d)");
    await user.click(create);

    await waitFor(() => expect(api.to("POST", P.accept)).toHaveLength(1));
    expect(api.to("POST", P.accept)[0]?.init.body).toEqual({
      create_card: true,
      title: "SRE (m/w/d)",
      company: "Falkenberg Systems",
    });
    expect(await screen.findByTestId("gmail-review-outcome")).toHaveTextContent(
      "A new card was created.",
    );
  });

  it("does not offer a new card when the server says none can be created", async () => {
    mockApi(queueRoutes(makeReviewItem({ can_create_card: false })));
    renderWithProviders(<ReviewQueue />);
    await screen.findByTestId("gmail-review-item");
    expect(
      screen.queryByRole("radio", { name: "None yet: create a new card" }),
    ).not.toBeInTheDocument();
  });

  it("dismisses a message; it leaves the queue", async () => {
    const user = userEvent.setup();
    const api = mockApi(queueRoutes());
    renderWithProviders(<ReviewQueue />);
    await screen.findByTestId("gmail-review-item");

    await user.click(screen.getByRole("button", { name: /^Dismiss message:/ }));
    await waitFor(() => expect(screen.queryByTestId("gmail-review-item")).not.toBeInTheDocument());
    expect(api.to("POST", P.reject)[0]?.init.params?.path).toEqual({ item_id: 1 });
    expect(api.to("POST", P.accept)).toHaveLength(0);
    expect(screen.getByTestId("gmail-review-outcome")).toHaveTextContent(
      "The message was dismissed.",
    );
  });

  it("shows the error beside the item when the decision could not be saved", async () => {
    const user = userEvent.setup();
    const routes = queueRoutes();
    routes.POST![P.accept] = () => {
      throw apiError(409, {
        code: "gmail_review_already_resolved",
        message: "This message was already handled.",
      });
    };
    mockApi(routes);
    renderWithProviders(<ReviewQueue />);
    const item = await screen.findByTestId("gmail-review-item");
    await user.click(screen.getByRole("radio", { name: /Platform Engineer/ }));
    await user.click(linkButton());
    expect(await within(item).findByRole("alert")).toHaveTextContent(
      "This message was already handled.",
    );
  });

  it("says so when nothing is waiting, and offers retry when the queue can't be loaded", async () => {
    const routes: Routes = {
      GET: { [P.review]: { items: [], open_count: 0 }, [P.board]: makeBoard([]) },
    };
    mockApi(routes);
    const { unmount } = renderWithProviders(<ReviewQueue />);
    expect(await screen.findByText("Nothing is waiting for a decision.")).toBeVisible();
    unmount();

    mockApi({
      GET: {
        [P.review]: () => {
          throw apiError(500, { message: "The server had a problem." });
        },
        [P.board]: makeBoard([]),
      },
    });
    renderWithProviders(<ReviewQueue />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load the review queue");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("renders email text as text, never as markup", async () => {
    const item = makeReviewItem();
    item.message.subject = '<img src=x onerror="alert(1)"> https://evil.example/x';
    mockApi(queueRoutes(item));
    const { container } = renderWithProviders(<ReviewQueue />);
    await screen.findByTestId("gmail-review-item");
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector('a[href*="evil.example"]')).toBeNull();
    expect(
      screen.getByText(/<img src=x onerror="alert\(1\)"> https:\/\/evil\.example\/x/),
    ).toBeVisible();
  });
});
