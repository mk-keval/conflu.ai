import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { postPositionSize } from '@/api/risk';
import { cn } from '@/lib/cn';
import { formatPrice } from '@/lib/format';
import type { PositionSizeResult } from '@/types/risk';

export function PositionSizer() {
  const [entry, setEntry] = useState(100);
  const [stop, setStop] = useState(95);
  const [accountValue, setAccountValue] = useState(100000);
  const [gateVerdict, setGateVerdict] = useState<'PASS' | 'CONDITIONAL' | ''>('');
  const [riskBudgetPct, setRiskBudgetPct] = useState(1.0);
  const [capPct, setCapPct] = useState(25.0);

  const mutation = useMutation({
    mutationFn: () =>
      postPositionSize({
        entry,
        stop,
        gate_verdict: gateVerdict === '' ? null : gateVerdict,
        risk_budget_pct: riskBudgetPct,
        cap_pct: capPct,
        account_value: accountValue > 0 ? accountValue : null,
      }),
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    mutation.mutate();
  }

  return (
    <div className="space-y-4">
      <form
        onSubmit={handleSubmit}
        className="border-dark-600 bg-dark-800 space-y-3 rounded border p-3"
      >
        <div>
          <h3 className="text-dark-100 text-xs font-semibold">Position Sizing</h3>
          <p className="text-dark-400 mt-1 text-[10px]">
            Uses the same stop-distance risk model as the trade workflow
            (risk budget / stop distance, capped, CONDITIONAL halved).
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-dark-300 mb-1 block text-xs">Entry</label>
            <input
              type="number"
              value={entry}
              onChange={(e) => setEntry(Number(e.target.value))}
              min={0.01}
              step={0.01}
              className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
            />
          </div>
          <div>
            <label className="text-dark-300 mb-1 block text-xs">Stop</label>
            <input
              type="number"
              value={stop}
              onChange={(e) => setStop(Number(e.target.value))}
              min={0.01}
              step={0.01}
              className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-dark-300 mb-1 block text-xs">Account value (optional)</label>
            <input
              type="number"
              value={accountValue}
              onChange={(e) => setAccountValue(Number(e.target.value))}
              min={0}
              step={1000}
              className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
            />
          </div>
          <div>
            <label className="text-dark-300 mb-1 block text-xs">Gate verdict</label>
            <select
              value={gateVerdict}
              onChange={(e) => setGateVerdict(e.target.value as 'PASS' | 'CONDITIONAL' | '')}
              className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
            >
              <option value="">None</option>
              <option value="PASS">PASS</option>
              <option value="CONDITIONAL">CONDITIONAL (half size)</option>
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-dark-300 mb-1 block text-xs">Risk budget (%)</label>
            <input
              type="number"
              value={riskBudgetPct}
              onChange={(e) => setRiskBudgetPct(Number(e.target.value))}
              min={0.1}
              max={10}
              step={0.1}
              className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
            />
          </div>
          <div>
            <label className="text-dark-300 mb-1 block text-xs">Max cap (%)</label>
            <input
              type="number"
              value={capPct}
              onChange={(e) => setCapPct(Number(e.target.value))}
              min={0.5}
              max={100}
              step={0.5}
              className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
            />
          </div>
        </div>

        <button
          type="submit"
          disabled={mutation.isPending}
          className={cn(
            'w-full rounded py-2 text-xs font-semibold transition-colors',
            mutation.isPending
              ? 'bg-dark-500 text-dark-300 cursor-not-allowed'
              : 'bg-accent text-white hover:bg-accent-dark'
          )}
        >
          {mutation.isPending ? 'Calculating...' : 'Calculate Position Size'}
        </button>

        {mutation.isError && (
          <p className="text-xs text-loss">
            Error: {(mutation.error as Error)?.message}
          </p>
        )}
      </form>

      {mutation.data && <PositionSizerResult data={mutation.data} />}
    </div>
  );
}

function PositionSizerResult({ data }: { data: PositionSizeResult }) {
  return (
    <div className="border-dark-600 bg-dark-800 rounded border p-3">
      <div className="mb-2 flex items-center justify-between">
        <h4 className="text-dark-200 text-xs font-semibold">Position Size</h4>
        <span className="text-dark-400 text-[10px]">Sizer: {data.sizer}</span>
      </div>
      <div className="space-y-1 text-xs">
        <Row label="Size" value={`${data.size_pct.toFixed(2)}%`} highlight />
        <Row label="Stop distance" value={`${data.stop_distance_pct.toFixed(4)}%`} />
        <Row label="Risk budget" value={`${data.risk_budget_pct.toFixed(2)}%`} />
        <Row label="Max cap" value={`${data.cap_pct.toFixed(2)}%`} />
        <Row label="Gate verdict" value={data.gate_verdict ?? 'None'} />
        {data.position_value != null && (
          <Row label="Position value" value={formatPrice(data.position_value)} />
        )}
        {data.risk_dollars != null && (
          <Row label="Risk ($ at stop)" value={formatPrice(data.risk_dollars)} />
        )}
      </div>
    </div>
  );
}

function Row({ label, value, highlight = false }: { label: string; value: string; highlight?: boolean }) {
  return (
    <div className="bg-dark-900 flex items-center justify-between rounded px-3 py-2">
      <span className="text-dark-300">{label}</span>
      <span className={cn('font-mono', highlight ? 'text-dark-50 font-semibold' : 'text-dark-100')}>
        {value}
      </span>
    </div>
  );
}
