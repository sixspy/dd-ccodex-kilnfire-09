import { api } from "../api.js";
const { ref, onMounted, defineComponent } = Vue;
export function createInspectDesk() {
  return defineComponent({
    name: "InspectDesk",
    setup() {
      const items = ref([]);
      const shadow = ref([]);
      const form = ref({ firing_id: 1, grade: "优等", qty: 10, note: "", mode: "formal", lock_key: "inspect-write", bay_code: "W-A1" });
      const msg = ref("");
      async function load() {
        const res = await api("/api/inspect");
        items.value = res.items || [];
        shadow.value = res.shadow || [];
      }
      async function submit() {
        msg.value = "";
        try {
          if (form.value.mode === "formal") {
            await api("/api/locks/acquire", { method: "POST", body: { lock_key: "inspect-write", ttl_seconds: 180 } });
          }
          const payload = { ...form.value };
          if (payload.grade !== "废品") delete payload.bay_code;
          await api("/api/inspect", { method: "POST", body: payload });
          msg.value = payload.grade === "废品" ? "废品签已冲减货位正式吨，请到货位仓页核对同屏吨位" : "";
          await load();
        } catch (e) { msg.value = e.message; }
      }
      onMounted(load);
      return { items, shadow, form, msg, submit, load };
    },
    template: `
    <div class="panel">
      <h3>出窑检选</h3>
      <p class="muted">正式检选必须对齐已封存窑次；影子模式写入旁路表。废品签须指定货位并冲减其正式吨。</p>
      <div class="row">
        <div><label>窑次ID</label><input type="number" v-model.number="form.firing_id" /></div>
        <div><label>等级</label><select v-model="form.grade"><option>优等</option><option>合格</option><option>次品</option><option>废品</option></select></div>
        <div><label>数量</label><input type="number" v-model.number="form.qty" /></div>
        <div><label>冲减货位</label><input v-model="form.bay_code" :disabled="form.grade !== '废品'" :class="{ 'tag-bad': form.grade === '废品' }" /></div>
        <div><label>模式</label><select v-model="form.mode"><option value="formal">正式</option><option value="shadow">影子</option></select></div>
        <div><label>&nbsp;</label><button class="primary" @click="submit">登记检选</button></div>
      </div>
      <p class="tag-bad" v-if="msg && msg.indexOf('已冲减') < 0">{{ msg }}</p>
      <p class="tag-ok" v-else-if="msg">{{ msg }}</p>
    </div>
    <div class="panel">
      <table>
        <thead><tr><th>ID</th><th>窑次</th><th>等级</th><th>数量</th><th>对齐封存</th><th>废品标</th><th>操作者</th></tr></thead>
        <tbody>
          <tr v-for="it in items" :key="it.id">
            <td>{{ it.id }}</td><td>{{ it.run_no }}</td>
            <td :class="it.is_scrap ? 'tag-bad' : ''">{{ it.grade }}</td>
            <td>{{ it.qty }}</td>
            <td :class="it.aligned_seal ? 'tag-ok' : 'tag-bad'">{{ it.aligned_seal ? '是' : '否' }}</td>
            <td :class="it.is_scrap ? 'tag-bad' : 'tag-ok'">{{ it.is_scrap ? '废品·冲减正式吨' : '成品' }}</td>
            <td>{{ it.operator }}</td>
          </tr>
        </tbody>
      </table>
    </div>`,
  });
}
