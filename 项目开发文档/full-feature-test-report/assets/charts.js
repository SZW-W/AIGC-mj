(function() {
  var style = getComputedStyle(document.documentElement);
  var accent = style.getPropertyValue('--accent').trim();
  var accent2 = style.getPropertyValue('--accent2').trim();
  var ink = style.getPropertyValue('--ink').trim();
  var muted = style.getPropertyValue('--muted').trim();
  var rule = style.getPropertyValue('--rule').trim();
  var bg2 = style.getPropertyValue('--bg2').trim();
  var danger = style.getPropertyValue('--danger').trim();

  // --- Chart 1: 通过率环形图 ---
  var c1 = echarts.init(document.getElementById('chart-passrate'), null, { renderer: 'svg' });
  c1.setOption({
    animation: false,
    tooltip: { trigger: 'item', appendToBody: true, formatter: '{b}: {c} ({d}%)' },
    legend: { bottom: 0, itemWidth: 12, itemHeight: 12, textStyle: { color: muted } },
    series: [{
      type: 'pie',
      radius: ['52%', '72%'],
      center: ['50%', '44%'],
      label: {
        show: true, position: 'center',
        formatter: '100%',
        fontSize: 30, fontWeight: 700, color: ink
      },
      itemStyle: { borderColor: bg2, borderWidth: 3 },
      data: [
        { value: 23, name: '通过（含修复后复测）', itemStyle: { color: accent } }
      ]
    }]
  });
  window.addEventListener('resize', function() { c1.resize(); });

  // --- Chart 2: 分组用例条形图 ---
  var c2 = echarts.init(document.getElementById('chart-groups'), null, { renderer: 'svg' });
  var groups = ['认证与导航', '工作台', '项目生命周期', '创作链路', '画布与成片', '项目治理'];
  c2.setOption({
    animation: false,
    tooltip: { trigger: 'axis', appendToBody: true, axisPointer: { type: 'shadow' } },
    legend: { top: 0, itemWidth: 12, itemHeight: 12, textStyle: { color: muted } },
    grid: { left: 8, right: 24, top: 36, bottom: 8, containLabel: true },
    xAxis: { type: 'value', minInterval: 1, axisLabel: { color: muted }, splitLine: { lineStyle: { color: rule } } },
    yAxis: { type: 'category', data: groups.slice().reverse(), axisLabel: { color: ink }, axisLine: { lineStyle: { color: rule } } },
    series: [
      {
        name: '通过', type: 'bar', stack: 'total', barWidth: 18,
        itemStyle: { color: accent },
        data: [3, 3, 5, 6, 3, 3].reverse()
      }
    ]
  });
  window.addEventListener('resize', function() { c2.resize(); });
})();
