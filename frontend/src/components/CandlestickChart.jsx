import React, { useEffect, useRef } from 'react';
import { createChart, ColorType } from 'lightweight-charts';
import { useTerminal } from '../context/TerminalContext';

export default function CandlestickChart({
  candles = [],
  showUnderlyingOverlay = true,
  height = 380,
}) {
  const containerRef = useRef(null);
  const chartRef = useRef(null);
  const candleSeriesRef = useRef(null);
  const volumeSeriesRef = useRef(null);
  const underlyingSeriesRef = useRef(null);
  const { darkMode } = useTerminal();

  // Initialize chart once
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;

    const chart = createChart(container, {
      width: container.clientWidth,
      height,
      layout: {
        fontFamily: 'Sahel, Tahoma, sans-serif',
      },
      rightPriceScale: {
        scaleMargins: { top: 0.1, bottom: 0.24 },
      },
      leftPriceScale: {
        visible: showUnderlyingOverlay,
        scaleMargins: { top: 0.15, bottom: 0.25 },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
      },
      crosshair: {
        mode: 1,
      },
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: '#00D4AA',
      downColor: '#FF4D6A',
      borderVisible: false,
      wickUpColor: '#00D4AA',
      wickDownColor: '#FF4D6A',
      priceScaleId: 'right',
    });

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: '',
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });

    const underlyingSeries = chart.addLineSeries({
      color: '#F59E0B',
      lineWidth: 2,
      priceScaleId: 'left',
      title: 'قیمت پایه',
      visible: showUnderlyingOverlay,
    });

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;
    underlyingSeriesRef.current = underlyingSeries;

    const resizeObserver = new ResizeObserver((entries) => {
      if (!entries.length) return;
      const { width } = entries[0].contentRect;
      if (width > 0) {
        chart.applyOptions({ width });
      }
    });
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      underlyingSeriesRef.current = null;
    };
  }, []);

  // Apply theme, height, and overlay visibility without recreating chart
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;

    const bgColor = darkMode ? '#0D1117' : '#ffffff';
    const textColor = darkMode ? '#7D899B' : '#475569';
    const gridColor = darkMode ? 'rgba(255, 255, 255, 0.06)' : 'rgba(226, 232, 240, 0.85)';
    const borderColor = darkMode ? 'rgba(255, 255, 255, 0.08)' : '#cbd5e1';

    chart.applyOptions({
      height,
      layout: {
        background: { type: ColorType.Solid, color: bgColor },
        textColor,
      },
      grid: {
        vertLines: { color: gridColor },
        horzLines: { color: gridColor },
      },
      rightPriceScale: { borderColor },
      leftPriceScale: { visible: showUnderlyingOverlay, borderColor },
      timeScale: { borderColor },
    });

    if (underlyingSeriesRef.current) {
      underlyingSeriesRef.current.applyOptions({ visible: showUnderlyingOverlay });
    }
  }, [darkMode, height, showUnderlyingOverlay]);

  // Update series data without recreating chart
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const volumeSeries = volumeSeriesRef.current;
    const underlyingSeries = underlyingSeriesRef.current;
    if (!chart || !candleSeries || !volumeSeries) return;

    if (!candles || candles.length === 0) {
      candleSeries.setData([]);
      volumeSeries.setData([]);
      if (underlyingSeries) underlyingSeries.setData([]);
      return;
    }

    const sorted = [...candles].sort((a, b) => Number(a.time) - Number(b.time));
    const deduped = [];
    let lastTime = null;
    for (const bar of sorted) {
      const t = Number(bar.time);
      if (t !== lastTime) {
        deduped.push(bar);
        lastTime = t;
      }
    }

    candleSeries.setData(
      deduped.map((c) => ({
        time: Number(c.time),
        open: Number(c.open),
        high: Number(c.high),
        low: Number(c.low),
        close: Number(c.close),
      }))
    );

    volumeSeries.setData(
      deduped.map((c) => ({
        time: Number(c.time),
        value: Number(c.volume || 0),
        color:
          Number(c.close) >= Number(c.open)
            ? 'rgba(0, 212, 170, 0.30)'
            : 'rgba(255, 77, 106, 0.30)',
      }))
    );

    if (underlyingSeries) {
      const spotData = showUnderlyingOverlay
        ? deduped
            .filter((c) => Number(c.underlying_close) > 0)
            .map((c) => ({
              time: Number(c.time),
              value: Number(c.underlying_close),
            }))
        : [];
      underlyingSeries.setData(spotData);
    }

    chart.timeScale().fitContent();
  }, [candles, showUnderlyingOverlay]);

  const isEmpty = !candles || candles.length === 0;

  return (
    <div className="relative w-full rounded-lg overflow-hidden" style={{ height }}>
      <div ref={containerRef} className="w-full h-full" />
      {isEmpty && (
        <div className="absolute inset-0 flex items-center justify-center rounded-lg border border-dashed border-slate-300 dark:border-slate-700 bg-white/80 dark:bg-slate-900/80 text-sm text-slate-500">
          داده‌ای برای نمایش نمودار کندل در این بازه یافت نشد.
        </div>
      )}
    </div>
  );
}
