import { useQuery } from '@tanstack/react-query';
import { fetchBacktest } from '@/api/backtest';
import { useBacktestStore } from '@/store/backtest';
import { BacktestForm } from './BacktestForm';
import { BacktestResult } from './BacktestResult';
import { ErrorBoundary } from '@/components/layout/ErrorBoundary';
import { cn } from '@/lib/cn';

function RecentRuns() {
  const { recentRunIds, selectedRunId, setSelectedRunId } = useBacktestStore();

  if (!recentRunIds.length) {
    return (
      <div className="border-dark-600 bg-dark-800 text-dark-300 rounded border border-dashed p-4 text-center text-xs">
        <h3 className="text-dark-50 mb-1 text-sm font-semibold">
          What is a backtest?
        </h3>
        <p className="text-dark-400 mb-2 max-w-md text-xs">
          A backtest replays your rules against real historical data to see how
          they would have performed. It proves nothing about the future — it
          filters out ideas that never worked at all.
        </p>
        <p className="text-dark-400 text-[10px]">
          Run your first test using the form to the left: pick a symbol,
          timeframe, and strategy parameters, then click Run.
        </p>
      </div>
    );
  }

  return (
    <div>
      <h3 className="text-dark-300 mb-2 text-xs font-semibold">Recent Runs</h3>
      <div className="space-y-1">
        {recentRunIds.map((runId) => (
          <RecentRunItem
            key={runId}
            runId={runId}
            isActive={runId === selectedRunId}
            onClick={() => setSelectedRunId(runId)}
          />
        ))}
      </div>
    </div>
  );
}

function RecentRunItem({
  runId,
  isActive,
  onClick,
}: {
  runId: string;
  isActive: boolean;
  onClick: () => void;
}) {
  const { data } = useQuery({
    queryKey: ['backtest', runId],
    queryFn: () => fetchBacktest(runId),
    staleTime: Infinity,
    gcTime: Infinity,
  });

  return (
    <button
      onClick={onClick}
      className={cn(
        'w-full rounded border px-3 py-2 text-left text-xs transition-colors',
        isActive
          ? 'border-accent bg-accent/10'
          : 'border-dark-600 bg-dark-800 hover:border-dark-500'
      )}
    >
      <p className="text-dark-50 font-medium">
        {data?.symbol ?? runId.slice(0, 8)}
        {data?.timeframe && (
          <span className="text-dark-400 ml-1">@{data.timeframe}</span>
        )}
      </p>
      <p className="text-dark-400 mt-0.5 text-[10px]">
        {data ? `${data.trades_count} trades` : 'Loading...'}
      </p>
    </button>
  );
}

function BacktestContent() {
  const { selectedRunId } = useBacktestStore();

  if (selectedRunId) {
    return (
      <div className="flex h-full flex-col">
        <BacktestResult runId={selectedRunId} />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="mx-4 mt-4 rounded border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">
        <span className="font-semibold">Research engine.</span> Runs use the
        same data, signals, ATR exits, sizing and metrics as the published
        research baseline — a lab for testing ideas, not live-decision evidence.
        Walk-forward, Monte Carlo, optimizer, comparison, regime detection and
        filter sweep stay disabled until verified (D-89).
      </div>
      <div className="flex flex-1 gap-4 p-4">
        <div className="w-80 shrink-0">
          <BacktestForm />
        </div>
        <div className="flex-1">
          <RecentRuns />
        </div>
      </div>
    </div>
  );
}

export function BacktestPage() {
  return (
    <ErrorBoundary>
      <BacktestContent />
    </ErrorBoundary>
  );
}
