/* Style the native Joomla Chart.js instances for the portfolio's dark graph paper. */
window.addEventListener('load', () => {
    if (!window.Chart?.getChart) return;

    document.querySelectorAll('.trading-overview [data-series] canvas').forEach((canvas) => {
        const chart = window.Chart.getChart(canvas);
        if (!chart) return;

        const series = canvas.closest('[data-series]').dataset.series;
        const drawdown = series === 'drawdown';
        const line = series !== 'daily';
        const ink = drawdown ? '#F2A64A' : '#67B7C0';
        for (const dataset of chart.data.datasets) {
            dataset.borderColor = ink;
            dataset.borderWidth = line ? 2 : 0;
            dataset.backgroundColor = line
                ? (drawdown ? 'rgba(242,166,74,.12)' : 'rgba(79,162,173,.16)')
                : dataset.data.map((value) => Number(value) < 0 ? '#D89652' : '#67B7C0');
            if (line) {
                dataset.pointRadius = 0;
                dataset.pointHoverRadius = 4;
                dataset.fill = 'origin';
                if (!drawdown) dataset.fill = 'start';
            }
        }

        const { x, y } = chart.options.scales;
        x.grid.display = false;
        x.ticks.color = '#A7B0BA';
        x.ticks.maxRotation = 0;
        x.ticks.maxTicksLimit = canvas.clientWidth < 480 ? 4 : 6;
        y.grid.color = 'rgba(167,176,186,.15)';
        y.ticks.color = '#A7B0BA';
        y.ticks.maxTicksLimit = 6;
        if (series !== 'equity') {
            y.ticks.callback = (value) => value + '%';
        }
        chart.options.plugins.legend.display = false;
        chart.options.interaction.mode = 'index';
        chart.options.interaction.intersect = false;
        chart.update('none');
    });
}, { once: true });
