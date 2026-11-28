window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["screens-view"] = {
  template: `
  <div class="panel">
    <h2>屏幕台账</h2>
    <p class="lead">物理终端绑定分区、分辨率与在线状态；当前激活覆盖与残缺态同屏可核。</p>
    <table>
      <thead><tr><th>编码</th><th>标题</th><th>分区</th><th>分辨率</th><th>状态</th><th>风险</th><th>当前覆盖</th></tr></thead>
      <tbody>
        <tr v-for="s in items" :key="s.id">
          <td>{{ s.code }}</td><td>{{ s.title }}</td><td>{{ s.zone_title }}</td>
          <td>{{ s.resolution }}</td>
          <td><span class="badge" :class="s.status==='online'?'':(s.status==='maintenance'?'bad':'warn')">{{ s.status_label }}</span></td>
          <td>{{ s.risk_level }}</td>
          <td>
            <template v-if="s.active_override">
              <span class="badge" :class="s.override_malformed ? 'bad' : ''">
                {{ s.active_override.effect }}
                <template v-if="s.active_override.effect==='force_playlist'"> #{{ s.active_override.playlist_id || "缺号" }}</template>
                <template v-if="s.active_override.effect==='force_asset'"> 素材#{{ s.active_override.asset_id || "缺号" }}</template>
              </span>
              <span v-if="s.override_malformed" class="err">残缺·求值降级</span>
            </template>
            <span v-else>—</span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>`,
  data() { return { items: [] }; },
  async mounted() { this.items = (await SB.api("/api/screens")).items; }
};
