import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { runBacktest } from '@/api/backtest';
import { useBacktestStore } from '@/store/backtest';
import { cn } from '@/lib/cn';
import type { BacktestRequest, ResearchSetup } from '@/types/backtest';

const SETUP_OPTIONS: ReadonlyArray<{ value: ResearchSetup; label: string }> = [
  { value: 'statistical_mean_reversion', label: 'Statistical Mean Reversion' },
  { value: 'breakout_52week', label: '52-Week Breakout' },
  { value: 'low_vol_setup', label: 'Low Volatility' },
  { value: 'volume_trend_accumulation', label: 'Volume Trend Accumulation' },
];

interface FormState {
  symbols: string;
  start: string;
  end: string;
  initial_cash: number;
  fees_bps: number;
  slippage_bps: number;
  setup: ResearchSetup;
  risk_pct: number;
}

const defaults: FormState = {
  symbols: 'AAPL,MSFT',
  // The research engine needs ~200 bars of warm-up for ema200; three years
  // keeps the default window honest and avoids a rejected short panel.
  start: new Date(Date.now() - 3 * 365 * 24 * 60 * 60 * 1000)
    .toISOString()
    .split('T')[0],
  end: new Date().toISOString().split('T')[0],
  initial_cash: 100_000,
  fees_bps: 10,
  slippage_bps: 5,
  setup: 'statistical_mean_reversion',
  risk_pct: 0.5,
};

export function BacktestForm() {
  const [form, setForm] = useState<FormState>(defaults);
  const navigate = useNavigate();
  const addRunId = useBacktestStore((s) => s.addRunId);

  const mutation = useMutation({
    mutationFn: (body: BacktestRequest) => runBacktest(body),
    onSuccess: (data) => {
      addRunId(data.run_id);
      navigate(`/backtest/result/${data.run_id}`);
    },
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const symbols = form.symbols
      .split(',')
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);

    if (symbols.length === 0) return;

    const body: BacktestRequest = {
      symbols,
      start: form.start,
      end: form.end,
      initial_cash: form.initial_cash,
      fees_bps: form.fees_bps,
      slippage_bps: form.slippage_bps,
      // Sizing is ATR risk based inside the research engine; the old fixed/ATR/
      // Kelly picker is intentionally gone (D-89).
      position_sizing: 'fixed',
      sizing_params: {},
      signal_params: {
        setup: form.setup,
        risk_pct: form.risk_pct,
      },
    };

    mutation.mutate(body);
  }

  function update<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="border-dark-600 bg-dark-800 space-y-4 rounded border p-4"
    >
      <h3 className="text-dark-100 text-sm font-semibold">Run Backtest</h3>

      {/* Symbols */}
      <div>
        <label className="text-dark-300 mb-1 block text-xs">
          Symbols (comma-separated)
        </label>
        <input
          type="text"
          value={form.symbols}
          onChange={(e) => update('symbols', e.target.value)}
          placeholder="AAPL,MSFT,GOOGL"
          className="border-dark-500 bg-dark-700 text-dark-50 placeholder-dark-400 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
        />
      </div>

      {/* Date Range */}
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="text-dark-300 mb-1 block text-xs">Start</label>
          <input
            type="date"
            value={form.start}
            onChange={(e) => update('start', e.target.value)}
            className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
          />
        </div>
        <div>
          <label className="text-dark-300 mb-1 block text-xs">End</label>
          <input
            type="date"
            value={form.end}
            onChange={(e) => update('end', e.target.value)}
            className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
          />
        </div>
      </div>

      {/* Cash */}
      <div>
        <label className="text-dark-300 mb-1 block text-xs">Initial Cash</label>
        <input
          type="number"
          value={form.initial_cash}
          onChange={(e) => update('initial_cash', Number(e.target.value))}
          min={1000}
          step={1000}
          className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
        />
      </div>

      {/* Fees & Slippage */}
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="text-dark-300 mb-1 block text-xs">Fees (bps)</label>
          <input
            type="number"
            value={form.fees_bps}
            onChange={(e) => update('fees_bps', Number(e.target.value))}
            min={0}
            className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
          />
        </div>
        <div>
          <label className="text-dark-300 mb-1 block text-xs">
            Slippage (bps)
          </label>
          <input
            type="number"
            value={form.slippage_bps}
            onChange={(e) => update('slippage_bps', Number(e.target.value))}
            min={0}
            className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
          />
        </div>
      </div>

      {/* Setup (research engine) */}
      <div>
        <label className="text-dark-300 mb-1 block text-xs">
          Setup (research engine)
        </label>
        <select
          value={form.setup}
          onChange={(e) => update('setup', e.target.value as ResearchSetup)}
          className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
        >
          {SETUP_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
        <p className="text-dark-400 mt-1 text-[10px]">
          Signals use the published research rules with ATR stops and next-open
          entries. Position sizing is ATR risk based (fixed setting).
        </p>
      </div>

      {/* Risk per trade */}
      <div>
        <label className="text-dark-300 mb-1 block text-xs">
          Risk per trade (%)
        </label>
        <input
          type="number"
          value={form.risk_pct}
          onChange={(e) => update('risk_pct', Number(e.target.value))}
          min={0.05}
          max={5}
          step={0.05}
          className="border-dark-500 bg-dark-700 text-dark-50 w-full rounded border px-3 py-1.5 text-sm focus:border-accent focus:outline-none"
        />
        <p className="text-dark-400 mt-1 text-[10px]">
          Needs ~220 daily bars per symbol for indicator warm-up; shorter
          windows are rejected instead of reported as results.
        </p>
      </div>

      {/* Submit */}
      <button
        type="submit"
        disabled={mutation.isPending}
        className={cn(
          'w-full rounded py-2 text-sm font-semibold transition-colors',
          mutation.isPending
            ? 'bg-dark-500 text-dark-300 cursor-not-allowed'
            : 'bg-accent text-white hover:bg-accent-dark'
        )}
      >
        {mutation.isPending ? 'Running...' : 'Run Backtest'}
      </button>

      {mutation.isError && (
        <p className="text-xs text-loss">
          Error: {(mutation.error as Error)?.message}
        </p>
      )}
    </form>
  );
}
