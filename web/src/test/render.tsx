// What: the test renderer — wraps a component in the same providers as the app (Mantine with
//       the project theme, TanStack Query) so component and hook tests see what users see.
// Why: Mantine components throw without their provider; `env="test"` turns transitions and
//      portals' animations off so assertions do not wait for them.
// Used by: every *.test.tsx.

import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  render,
  renderHook,
  type RenderHookOptions,
  type RenderHookResult,
  type RenderOptions,
  type RenderResult,
} from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";

import { cssVariablesResolver, theme } from "@/theme";

/** A query client for tests: nothing is retried or cached beyond the test. */
export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: Infinity },
      mutations: { retry: false },
    },
  });
}

export interface ProviderOptions {
  /** Share one client between renders to simulate "the page was opened again". */
  queryClient?: QueryClient;
}

export function TestProviders({
  children,
  queryClient,
}: ProviderOptions & { children: ReactNode }) {
  return (
    <MantineProvider theme={theme} cssVariablesResolver={cssVariablesResolver} env="test">
      <QueryClientProvider client={queryClient ?? createTestQueryClient()}>
        {children}
      </QueryClientProvider>
    </MantineProvider>
  );
}

function wrapperFor(options: ProviderOptions) {
  const queryClient = options.queryClient ?? createTestQueryClient();
  return function Wrapper({ children }: { children: ReactNode }) {
    return <TestProviders queryClient={queryClient}>{children}</TestProviders>;
  };
}

export function renderWithProviders(
  ui: ReactElement,
  options: ProviderOptions & Omit<RenderOptions, "wrapper"> = {},
): RenderResult {
  const { queryClient, ...rest } = options;
  return render(ui, { wrapper: wrapperFor({ queryClient }), ...rest });
}

export function renderHookWithProviders<TResult, TProps>(
  hook: (props: TProps) => TResult,
  options: ProviderOptions & Omit<RenderHookOptions<TProps>, "wrapper"> = {},
): RenderHookResult<TResult, TProps> {
  const { queryClient, ...rest } = options;
  return renderHook(hook, { wrapper: wrapperFor({ queryClient }), ...rest });
}
