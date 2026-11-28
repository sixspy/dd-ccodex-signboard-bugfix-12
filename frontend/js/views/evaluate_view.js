window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["evaluate-view"] = {
  template: `
  <div class="panel">
    <h2>在线求值</h2>
    <p class="lead">给定屏幕与时刻，计算应播内容（覆盖优先）。残缺覆盖会显式降级，禁止按强制清单/素材假绿上屏。</p>
    <div class="row-form">
      <input v-model.number="screen_id" type="number" placeholder="屏幕ID" />
      <input v-model="now_hm" placeholder="HH:MM" />
      <input v-model="weekday" placeholder="星期1-7" />
      <button class="primary" @click="run">求值</button>
    </div>
    <div v-if="result" class="stat" :class="result.degraded ? 'degraded' : ''">
      <span>来源 {{ result.source }}<template v-if="result.effect"> · 效果 {{ result.effect }}</template></span>
      <b v-if="result.degraded" class="degrade-title">已降级（残缺覆盖未上屏）</b>
      <b v-else>求值正常</b>
      <span v-if="result.reason">原因：{{ result.reason }}</span>
      <span v-if="result.play && result.play.kind === 'playlist'">
        播放清单 forced={{ result.play.forced }}，条目 {{ result.play.items.length }}
      </span>
      <span v-else-if="result.play && result.play.kind === 'asset'">
        强制素材 {{ result.play.asset ? result.play.asset.code : "—" }}
      </span>
      <span v-else-if="!result.degraded">无具体播放内容</span>
    </div>
    <pre style="white-space:pre-wrap;background:#0d1828;padding:12px;border-radius:10px;">{{ resultText }}</pre>
    <p class="err" v-if="error">{{ error }}</p>
  </div>`,
  data() { return { screen_id: 1, now_hm: "10:30", weekday: "1", resultText: "", result: null, error: "" }; },
  methods: {
    async run() {
      this.error = "";
      try {
        const r = await SB.api("/api/evaluate/screen", {
          method: "POST",
          body: JSON.stringify({ screen_id: this.screen_id, now_hm: this.now_hm, weekday: this.weekday })
        });
        this.result = r;
        this.resultText = JSON.stringify(r, null, 2);
      } catch (e) { this.error = e.message; }
    }
  }
};
