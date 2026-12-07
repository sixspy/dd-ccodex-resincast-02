const QaDesk = {
  props: ['items'],
  template: `
    <div class="rc-card"><h2>硬度样</h2>
      <p class="rc-hint">回样齐套才盖章：结果「待检」或未签字时，正式合格章栏保持空白。</p>
      <table class="rc-table">
        <thead><tr><th>样号</th><th>工单</th><th>结果</th><th>签字时间</th><th>正式合格章</th></tr></thead>
        <tbody>
          <tr v-for="s in items" :key="s.id">
            <td>{{ s.sample_code }}</td>
            <td>{{ s.job_code }}</td>
            <td>{{ s.result }}</td>
            <td>{{ s.resulted_at || '—' }}</td>
            <td>{{ s.formal_hardness_stamp ? '已盖' : '空白' }}</td>
          </tr>
        </tbody>
      </table>
    </div>`
};
