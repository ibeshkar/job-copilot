// What: usage and cost of the user's own AI actions: tokens, estimated spend, and where they
//       went (per action, per model, per workflow).
// Why: every AI step costs money; the user sees what theirs cost. All numbers come from the
//      server's usage log; costs are estimates from the model's list price.
// Used by: MemoryView.tsx.

"use client";

import { Alert, NativeSelect, Skeleton, Table, Text, Title } from "@mantine/core";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { ErrorAlert } from "@/components";
import type { ApiError } from "@/lib/api";

import { fetchUsage, memoryKeys, type Metrics, type UsageSummary } from "./api";
import classes from "./memory.module.css";
import {
  actionLabel,
  formatCost,
  formatLatency,
  formatTokens,
  periodSince,
  USAGE_PERIODS,
  type UsagePeriod,
} from "./memory-model";

function MetricsTable({
  caption,
  rows,
  nameHeader,
}: {
  caption: string;
  rows: Metrics[];
  nameHeader: string;
}) {
  if (rows.length === 0) return null;
  return (
    <>
      <Title order={3} size="h5" className={classes.tableTitle}>
        {caption}
      </Title>
      <Table.ScrollContainer minWidth={520}>
        <Table striped={false} withRowBorders verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th scope="col">{nameHeader}</Table.Th>
              <Table.Th scope="col" className={classes.numeric}>
                Calls
              </Table.Th>
              <Table.Th scope="col" className={classes.numeric}>
                Tokens in
              </Table.Th>
              <Table.Th scope="col" className={classes.numeric}>
                Tokens out
              </Table.Th>
              <Table.Th scope="col" className={classes.numeric}>
                Est. cost
              </Table.Th>
              <Table.Th scope="col" className={classes.numeric}>
                Avg. time
              </Table.Th>
              <Table.Th scope="col" className={classes.numeric}>
                Retries
              </Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((row) => (
              <Table.Tr key={`${row.provider}:${row.name}`}>
                <Table.Th scope="row">
                  {row.name}
                  {row.provider ? (
                    <Text span size="xs" c="dimmed">
                      {" "}
                      ({row.provider})
                    </Text>
                  ) : null}
                </Table.Th>
                <Table.Td className={classes.numeric}>{formatTokens(row.calls)}</Table.Td>
                <Table.Td className={classes.numeric}>{formatTokens(row.input_tokens)}</Table.Td>
                <Table.Td className={classes.numeric}>{formatTokens(row.output_tokens)}</Table.Td>
                <Table.Td className={classes.numeric}>{formatCost(row.cost_usd)}</Table.Td>
                <Table.Td className={classes.numeric}>
                  {formatLatency(row.average_latency_ms)}
                </Table.Td>
                <Table.Td className={classes.numeric}>{formatTokens(row.retries)}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </>
  );
}

export function UsagePanel() {
  const [period, setPeriod] = useState<UsagePeriod>("all");
  // The start of the period is fixed when the period is chosen, so the query key is stable.
  const since = useMemo(() => periodSince(period), [period]);
  const usage = useQuery<UsageSummary, ApiError>({
    queryKey: memoryKeys.usage(since),
    queryFn: ({ signal }) => fetchUsage(since, signal),
    placeholderData: keepPreviousData,
  });
  const data = usage.data;
  const empty = data !== undefined && data.period.total_tokens === 0 && data.by_action.length === 0;

  return (
    <div data-testid="usage-panel">
      <NativeSelect
        label="Period"
        data={USAGE_PERIODS.map((item) => ({ value: item.value, label: item.label }))}
        value={period}
        onChange={(event) => setPeriod(event.currentTarget.value as UsagePeriod)}
        maw="14rem"
        mb="md"
      />
      <ErrorAlert
        error={usage.error}
        title="Couldn't load your usage"
        onRetry={() => void usage.refetch()}
        retrying={usage.isFetching}
      />
      {usage.isPending ? (
        <Skeleton height={90} role="status" aria-label="Loading your usage" />
      ) : null}
      {data ? (
        <>
          {data.budget_warning ? (
            <Alert color="yellow" variant="light" role="status" mb="md" title="Token budget">
              {data.budget_warning}
            </Alert>
          ) : null}
          <dl className={classes.totals}>
            <div className={classes.total}>
              <dt>Tokens sent</dt>
              <dd>{formatTokens(data.period.input_tokens)}</dd>
            </div>
            <div className={classes.total}>
              <dt>Tokens received</dt>
              <dd>{formatTokens(data.period.output_tokens)}</dd>
            </div>
            <div className={classes.total}>
              <dt>Estimated cost</dt>
              <dd>{formatCost(data.period.cost_usd)}</dd>
            </div>
            <div className={classes.total}>
              <dt>All time</dt>
              <dd>{formatCost(data.all_time.cost_usd)}</dd>
            </div>
          </dl>
          {data.last_action ? (
            <Text size="sm" mb="xs">
              Last action: {actionLabel(data.last_action.action)} ({data.last_action.usage.label}).
            </Text>
          ) : null}
          <Text size="sm" c="dimmed">
            Costs are estimates from the model&apos;s list prices in US dollars. The token budget of
            this server is {formatTokens(data.token_budget)} tokens per session.
          </Text>
          {empty ? (
            <Text size="sm" mt="sm" data-testid="no-usage">
              No AI actions in this period. Analysing a job, writing drafts, chatting and indexing
              documents show up here.
            </Text>
          ) : null}
          {data.by_action.length > 0 ? (
            <>
              <Title order={3} size="h5" className={classes.tableTitle}>
                By action
              </Title>
              <Table.ScrollContainer minWidth={420}>
                <Table withRowBorders verticalSpacing={6}>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th scope="col">Action</Table.Th>
                      <Table.Th scope="col" className={classes.numeric}>
                        Runs
                      </Table.Th>
                      <Table.Th scope="col" className={classes.numeric}>
                        Tokens in
                      </Table.Th>
                      <Table.Th scope="col" className={classes.numeric}>
                        Tokens out
                      </Table.Th>
                      <Table.Th scope="col" className={classes.numeric}>
                        Est. cost
                      </Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {data.by_action.map((row) => (
                      <Table.Tr key={row.action}>
                        <Table.Th scope="row">{actionLabel(row.action)}</Table.Th>
                        <Table.Td className={classes.numeric}>{formatTokens(row.runs)}</Table.Td>
                        <Table.Td className={classes.numeric}>
                          {formatTokens(row.input_tokens)}
                        </Table.Td>
                        <Table.Td className={classes.numeric}>
                          {formatTokens(row.output_tokens)}
                        </Table.Td>
                        <Table.Td className={classes.numeric}>{formatCost(row.cost_usd)}</Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
            </>
          ) : null}
          <MetricsTable caption="By model" nameHeader="Model" rows={data.by_model} />
          <MetricsTable caption="By workflow" nameHeader="Workflow" rows={data.by_workflow} />
        </>
      ) : null}
    </div>
  );
}
