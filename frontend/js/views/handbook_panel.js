const HandbookPanel = {
  props: ['sections'],
  template: `
    <div>
      <div class="rc-card">
        <h3>硬度回样闸（须知）</h3>
        <p>硬度样未回、未签字或不合格时，禁止盖脱模合格章；正式合格章栏保持空白。
        五页对账：硬度页认回样结果，工单页认脱模状态，料桶页只看余量，指标台只计签字齐套的合格数。</p>
      </div>
      <div class="rc-card" v-for="s in sections" :key="s.id"><h3>{{ s.title }}</h3><p>{{ s.body }}</p></div>
    </div>`
};
