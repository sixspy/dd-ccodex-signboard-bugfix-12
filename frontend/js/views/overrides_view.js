window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["overrides-view"] = {
  template: `
  <div class="panel">
    <h2>单屏覆盖</h2>
    <p class="lead">临时强制清单 / 空屏 / 单素材，求值优先于正式发布。强制清单必须带清单号、强制单素材必须带素材号，残缺载荷正式口拒写。</p>
    <div class="row-form">
      <input v-model.number="form.screen_id" type="number" placeholder="屏幕ID" />
      <select v-model="form.effect">
        <option value="force_blank">强制空屏</option>
        <option value="force_playlist">强制清单</option>
        <option value="force_asset">强制单素材</option>
      </select>
      <input v-model.number="form.playlist_id" type="number" :disabled="form.effect!=='force_playlist'" :placeholder="form.effect==='force_playlist' ? '清单ID(必填)' : '清单ID(本效果不用)'" />
      <input v-model.number="form.asset_id" type="number" :disabled="form.effect!=='force_asset'" :placeholder="form.effect==='force_asset' ? '素材ID(必填)' : '素材ID(本效果不用)'" />
      <input v-model="form.note" placeholder="备注(可选)" />
      <button class="primary" @click="create">正式覆盖</button>
    </div>
    <p class="err" v-if="error">{{ error }}</p>
    <table>
      <thead><tr><th>ID</th><th>屏幕</th><th>效果</th><th>清单号</th><th>素材号</th><th>生效</th><th>残缺</th><th>备注</th></tr></thead>
      <tbody>
        <tr v-for="o in items" :key="o.id">
          <td>{{ o.id }}</td><td>{{ o.screen_code }}</td><td>{{ o.effect }}</td>
          <td>{{ o.playlist_id || "—" }}</td><td>{{ o.asset_id || "—" }}</td>
          <td>{{ o.active ? "是" : "否" }}</td>
          <td><span v-if="isMalformed(o)" class="badge bad">残缺</span><span v-else>—</span></td>
          <td>{{ o.note || "—" }}</td>
        </tr>
      </tbody>
    </table>
  </div>`,
  data() { return { items: [], error: "", form: { screen_id: 1, effect: "force_blank", playlist_id: null, asset_id: null, note: "" } }; },
  async mounted() { await this.refresh(); },
  methods: {
    isMalformed(o) {
      return (o.effect === "force_playlist" && !o.playlist_id)
        || (o.effect === "force_asset" && !o.asset_id);
    },
    // BUGFIX-12：前端先做效果-载荷联检，服务端同口径为最终闸口。
    validate(body) {
      if (body.effect === "force_playlist" && !(body.playlist_id >= 1)) {
        return "强制清单覆盖必须携带清单号，残缺载荷正式口将拒写";
      }
      if (body.effect === "force_asset" && !(body.asset_id >= 1)) {
        return "强制单素材覆盖必须携带素材号，残缺载荷正式口将拒写";
      }
      return "";
    },
    async refresh() {
      this.items = (await SB.api("/api/overrides")).items;
    },
    async create() {
      this.error = "";
      const body = { ...this.form };
      if (body.effect === "force_blank") { body.playlist_id = null; body.asset_id = null; }
      if (body.effect === "force_playlist") { body.asset_id = null; }
      if (body.effect === "force_asset") { body.playlist_id = null; }
      const msg = this.validate(body);
      if (msg) { this.error = msg; return; }
      try {
        await SB.api("/api/overrides/official", { method: "POST", body: JSON.stringify(body) });
        await this.refresh();
      } catch (e) { this.error = e.message; }
    }
  }
};
