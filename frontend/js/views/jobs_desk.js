const JobsDesk = {
  props: ['items'],
  template: `
    <div class="rc-card"><h2>浇注工单</h2>
      <p class="rc-hint">脱模状态只在硬度回样齐套并签字后才转「合格待出」；样未回时工单停留「待脱模」。</p>
      <table class="rc-table"><thead><tr><th>工单号</th><th>模具</th><th>配方</th><th>状态</th><th>脱模点检</th></tr></thead>
      <tbody><tr v-for="j in items" :key="j.id"><td>{{ j.job_code }}</td><td>{{ j.mold_code }}</td><td>{{ j.recipe_code }}</td><td>{{ j.status }}</td><td>{{ j.demold_checked ? '已点检' : '未点检' }}</td></tr></tbody></table></div>`
};
