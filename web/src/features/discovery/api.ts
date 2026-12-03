// What: every call the Jobs pages make to the discovery API, as query keys, fetchers and hooks.
// Why: one place knows the endpoints and which cached data a change touches. After an action
//      on a listing the API answers with the listing's new state; `putListing` writes it into
//      every cached page that shows the listing, so cards never disagree with each other.
// Used by: SearchView.tsx, SavedListingsView.tsx, ListingCard.tsx, SourcesView.tsx.

"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";

import { api, toApiError, unwrap, type ApiError } from "@/lib/api";

import type { ListingFilters } from "./filters";
import type {
  AlertFixtureImport,
  AppliedAnswer,
  ExampleSearch,
  LinkAnswer,
  Listing,
  ListingDetail,
  ListingPage,
  ManualEntryAnswer,
  ManualEntryRequest,
  PortalLink,
  PortalName,
  SaveAnswer,
  SearchCriteria,
  SearchPage,
  SearchSummary,
  Source,
  Sources,
} from "./types";

export { NO_FILTERS, type ListingFilters } from "./filters";

export const DEFAULT_PAGE_SIZE = 20;
export const PAGE_SIZES = [10, 20, 50] as const;

/** The run subject of "the search on the Jobs page" (see useTrackedRun). */
export const SEARCH_RUN_SUBJECT = "discovery:search";

export const discoveryKeys = {
  all: ["discovery"] as const,
  searches: ["discovery", "searches"] as const,
  searchPage: (searchId: number, page: number, pageSize: number) =>
    ["discovery", "searches", searchId, { page, pageSize }] as const,
  listings: ["discovery", "listings"] as const,
  listingPage: (filters: ListingFilters, page: number, pageSize: number) =>
    ["discovery", "listings", "page", filters, { page, pageSize }] as const,
  listingDetail: (listingId: number) => ["discovery", "listings", "detail", listingId] as const,
  sources: ["discovery", "sources"] as const,
  portalLinks: (criteria: SearchCriteria) => ["discovery", "portal-links", criteria] as const,
};

/** Runs an API call so that whatever it throws is an `ApiError`. */
async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

// ---------------------------------------------------------------- cache

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Returns `data` with `listing` replacing the older copy of the same listing, whatever cached
 * shape `data` is (a search page, a page of stored listings, a listing's detail). Anything
 * else is returned untouched.
 */
export function replaceListing(data: unknown, listing: Listing): unknown {
  if (!isRecord(data)) return data;
  if (Array.isArray(data.results) && "search_id" in data) {
    const page = data as unknown as SearchPage;
    if (!page.results.some((result) => result.listing.id === listing.id)) return data;
    return {
      ...page,
      results: page.results.map((result) =>
        result.listing.id === listing.id ? { ...result, listing } : result,
      ),
    };
  }
  if (Array.isArray(data.items) && "pages" in data) {
    const page = data as unknown as ListingPage;
    if (!page.items.some((item) => item.id === listing.id)) return data;
    return { ...page, items: page.items.map((item) => (item.id === listing.id ? listing : item)) };
  }
  if (data.id === listing.id && typeof data.description === "string" && "source_kind" in data) {
    return { ...listing, description: data.description };
  }
  return data;
}

/** Writes a listing's new state into every cached page that shows it. */
export function putListing(queryClient: QueryClient, listing: Listing): void {
  queryClient.setQueriesData<unknown>({ queryKey: discoveryKeys.all }, (data: unknown) =>
    replaceListing(data, listing),
  );
}

// ---------------------------------------------------------------- searches

export function useSearches() {
  return useQuery<SearchSummary[], ApiError>({
    queryKey: discoveryKeys.searches,
    queryFn: ({ signal }) =>
      call(async () => unwrap(await api.GET("/api/v1/discovery/searches", { signal }))),
  });
}

export function fetchSearchPage(
  searchId: number,
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<SearchPage> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/discovery/searches/{search_id}", {
        params: { path: { search_id: searchId }, query: { page, page_size: pageSize } },
        signal,
      }),
    ),
  );
}

/** A page of a finished search. Served from the stored result: no provider is asked again. */
export function useSearchPage(searchId: number | null, page: number, pageSize: number) {
  return useQuery<SearchPage, ApiError>({
    queryKey: discoveryKeys.searchPage(searchId ?? 0, page, pageSize),
    enabled: searchId !== null,
    queryFn: ({ signal }) => fetchSearchPage(searchId ?? 0, page, pageSize, signal),
    placeholderData: keepPreviousData,
  });
}

export function startSearch(
  criteria: SearchCriteria,
  pageSize: number,
  headers: Record<"Idempotency-Key", string>,
) {
  return call(async () =>
    unwrap(
      await api.POST("/api/v1/discovery/searches", {
        params: { header: headers },
        body: { criteria, page_size: pageSize },
      }),
    ),
  );
}

export function fetchExampleSearch(): Promise<ExampleSearch> {
  return call(async () => unwrap(await api.GET("/api/v1/discovery/example-search")));
}

/**
 * "Continue searching on the portal" links for these criteria. Built by the server from fixed
 * templates; nothing is requested from the portals. Navigation for the user, not results.
 */
export function usePortalLinks(criteria: SearchCriteria, enabled = true) {
  return useQuery<PortalLink[], ApiError>({
    queryKey: discoveryKeys.portalLinks(criteria),
    enabled,
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(await api.POST("/api/v1/discovery/portal-links", { body: { criteria }, signal })),
      ),
    staleTime: 5 * 60_000,
  });
}

// ---------------------------------------------------------------- stored listings

export function useListings(filters: ListingFilters, page: number, pageSize: number) {
  return useQuery<ListingPage, ApiError>({
    queryKey: discoveryKeys.listingPage(filters, page, pageSize),
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(
          await api.GET("/api/v1/discovery/listings", {
            params: {
              query: {
                source_kind: filters.sourceKind || undefined,
                provider: filters.provider || undefined,
                data_origin: filters.dataOrigin || undefined,
                saved: filters.saved === "" ? undefined : filters.saved === "yes",
                q: filters.q.trim() || undefined,
                page,
                page_size: pageSize,
              },
            },
            signal,
          }),
        ),
      ),
    placeholderData: keepPreviousData,
  });
}

/** The full description of one listing (asked for only when the card is expanded). */
export function useListingDetail(listingId: number, enabled: boolean) {
  return useQuery<ListingDetail, ApiError>({
    queryKey: discoveryKeys.listingDetail(listingId),
    enabled,
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(
          await api.GET("/api/v1/discovery/listings/{listing_id}", {
            params: { path: { listing_id: listingId } },
            signal,
          }),
        ),
      ),
    staleTime: 60_000,
  });
}

export function useAddManualListing() {
  const queryClient = useQueryClient();
  return useMutation<ManualEntryAnswer, ApiError, ManualEntryRequest>({
    mutationFn: (body) =>
      call(async () => unwrap(await api.POST("/api/v1/discovery/listings/manual", { body }))),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: discoveryKeys.listings }),
  });
}

// ---------------------------------------------------------------- actions on one listing

type ListingAction = "open" | "apply-link" | "save" | "confirm-applied" | "ungroup";

const ACTION_PATHS = {
  open: "/api/v1/discovery/listings/{listing_id}/open",
  "apply-link": "/api/v1/discovery/listings/{listing_id}/apply-link",
  save: "/api/v1/discovery/listings/{listing_id}/save",
  "confirm-applied": "/api/v1/discovery/listings/{listing_id}/confirm-applied",
  ungroup: "/api/v1/discovery/listings/{listing_id}/ungroup",
} as const satisfies Record<ListingAction, string>;

function postAction<T>(action: ListingAction, listingId: number): Promise<T> {
  return call(
    async () =>
      unwrap(
        await api.POST(ACTION_PATHS[action], { params: { path: { listing_id: listingId } } }),
      ) as T,
  );
}

/**
 * The user's actions on one listing. Each answer carries the listing's new state, which is
 * written to the cache. Saving and confirming also change the board, so its data is refetched.
 */
export function useListingActions(listingId: number) {
  const queryClient = useQueryClient();
  const store = (listing: Listing): void => putListing(queryClient, listing);
  const boardChanged = (): void => {
    // The "on my board" filter of the stored listings, and the board pages' own data.
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.listings });
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
  };

  const open = useMutation<LinkAnswer, ApiError, void>({
    mutationFn: () => postAction<LinkAnswer>("open", listingId),
    onSuccess: (answer) => store(answer.listing),
  });
  /** Records that the application link was opened. Does NOT mark the card Applied. */
  const applyLink = useMutation<LinkAnswer, ApiError, void>({
    mutationFn: () => postAction<LinkAnswer>("apply-link", listingId),
    onSuccess: (answer) => store(answer.listing),
  });
  const save = useMutation<SaveAnswer, ApiError, void>({
    mutationFn: () => postAction<SaveAnswer>("save", listingId),
    onSuccess: (answer) => {
      store(answer.listing);
      boardChanged();
    },
  });
  /** The only action here that moves the board card to Applied. */
  const confirmApplied = useMutation<AppliedAnswer, ApiError, void>({
    mutationFn: () => postAction<AppliedAnswer>("confirm-applied", listingId),
    onSuccess: (answer) => {
      store(answer.listing);
      boardChanged();
    },
  });
  /** Splits another source's listing (`memberId`) off this card's group. */
  const ungroup = useMutation<Listing, ApiError, number>({
    mutationFn: (memberId) => postAction<Listing>("ungroup", memberId),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: discoveryKeys.all }),
  });
  const remove = useMutation<void, ApiError, void>({
    mutationFn: () =>
      call(async () => {
        await api.DELETE("/api/v1/discovery/listings/{listing_id}", {
          params: { path: { listing_id: listingId } },
        });
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: discoveryKeys.all }),
  });

  return { open, applyLink, save, confirmApplied, ungroup, remove };
}

// ---------------------------------------------------------------- sources

export function useSources() {
  return useQuery<Sources, ApiError>({
    queryKey: discoveryKeys.sources,
    queryFn: ({ signal }) =>
      call(async () => unwrap(await api.GET("/api/v1/discovery/sources", { signal }))),
  });
}

/** Changes to the source setup. Each refetches the list, so the screen shows the server's state. */
export function useSourceMutations() {
  const queryClient = useQueryClient();
  const refresh = (): void =>
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.sources });

  const setArbeitnow = useMutation<Source, ApiError, boolean>({
    mutationFn: (enabled) =>
      call(async () =>
        unwrap(await api.PATCH("/api/v1/discovery/sources/arbeitnow", { body: { enabled } })),
      ),
    onSettled: refresh,
  });
  const addBoard = useMutation<Source, ApiError, string>({
    mutationFn: (boardToken) =>
      call(async () =>
        unwrap(
          await api.POST("/api/v1/discovery/sources/greenhouse/boards", {
            body: { board_token: boardToken },
          }),
        ),
      ),
    onSuccess: refresh,
  });
  const setBoard = useMutation<Source, ApiError, { boardToken: string; enabled: boolean }>({
    mutationFn: ({ boardToken, enabled }) =>
      call(async () =>
        unwrap(
          await api.PATCH("/api/v1/discovery/sources/greenhouse/boards/{board_token}", {
            params: { path: { board_token: boardToken } },
            body: { enabled },
          }),
        ),
      ),
    onSettled: refresh,
  });
  const removeBoard = useMutation<void, ApiError, string>({
    mutationFn: (boardToken) =>
      call(async () => {
        await api.DELETE("/api/v1/discovery/sources/greenhouse/boards/{board_token}", {
          params: { path: { board_token: boardToken } },
        });
      }),
    onSuccess: refresh,
  });
  const setAlerts = useMutation<Source, ApiError, { portal: PortalName; enabled: boolean }>({
    mutationFn: ({ portal, enabled }) =>
      call(async () =>
        unwrap(
          await api.PUT("/api/v1/discovery/sources/{portal}/alerts", {
            params: { path: { portal } },
            body: { enabled },
          }),
        ),
      ),
    onSettled: refresh,
  });
  /** Offline mode only: imports the synthetic sample alert emails (labelled fixture). */
  const importFixtures = useMutation<AlertFixtureImport, ApiError, void>({
    mutationFn: () =>
      call(async () =>
        unwrap(await api.POST("/api/v1/discovery/alerts/import-fixtures", { body: {} })),
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: discoveryKeys.all }),
  });

  return { setArbeitnow, addBoard, setBoard, removeBoard, setAlerts, importFixtures };
}
