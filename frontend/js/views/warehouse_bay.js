import { api } from "../api.js";
const { ref, onMounted, defineComponent } = Vue;
export function createWarehouseBay() {
  return defineComponent({
    name: "WarehouseBay",
    setup() {
      const bays = ref([]);
      const puts = ref([]);
      const cuts = ref([]);
      const bayForm = ref({ bay_code: "", capacity: 200 });
      const putForm = ref({ inspect_lot_id: 1, bay_code: "W-A1", qty: 5 });
      const msg = ref("");
      async function load() {
        const res = await api("/api/warehouse");
        bays.value = res.bays || [];
        puts.value = res.puts || [];
        const cutRes = await api("/api/warehouse/scrap-cuts");
        cuts.value = cutRes.items || [];
      }
      async function createBay() { await api("/api/warehouse/bays", { method: "POST", body: bayForm.value }); await load(); }
      async function put() {
        try { await api("/api/warehouse/puts", { method: "POST", body: putForm.value }); await load(); }
        catch (e) { msg.value = e.message; }
      }
      onMounted(load);
      return { bays, puts, cuts, bayForm, putForm, msg, createBay, put };
    },
    template: `
    <div class="panel">
      <h3>货位仓</h3>
      <p class="muted">废品签禁止按成品入仓；废品须冲减货位正式吨，正式吨与废品吨同屏分列。</p>
      <div class="row">
        <div><label>货位码</label><input v-model="bayForm.bay_code" /></div>
        <div><label>容量</label><input type="number" v-model.number="bayForm.capacity" /></div>
        <div><label>&nbsp;</label><button class="primary" @click="createBay">新货位</button></div>
      </div>
      <div class="row" style="margin-top:10px">
        <div><label>检选批次ID</label><input type="number" v-model.number="putForm.inspect_lot_id" /></div>
        <div><label>货位</label><input v-model="putForm.bay_code" /></div>
        <div><label>数量</label><input type="number" v-model.number="putForm.qty" /></div>
        <div><label>&nbsp;</label><button class="ghost" @click="put">入仓</button></div>
      </div>
      <p class="tag-bad" v-if="msg">{{ msg }}</p>
    </div>
    <div class="grid">
      <div class="panel" v-for="b in bays" :key="b.id">
        <strong>{{ b.bay_code }}</strong>
        <p class="muted">成品占用 {{ b.used }} / {{ b.capacity }}</p>
        <table>
          <thead><tr><th>正式吨</th><th>废品吨</th></tr></thead>
          <tbody>
            <tr>
              <td class="tag-ok">{{ b.formal_ton }}</td>
              <td class="tag-bad">{{ b.scrap_ton }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <div class="panel">
      <h3>废品冲减簿</h3>
      <p class="muted">废品签逐笔冲减货位正式吨，账实可追；落败争用只留痕不写吨。</p>
      <table>
        <thead><tr><th>ID</th><th>检选批次</th><th>窑次</th><th>货位</th><th>冲减吨</th><th>操作者</th></tr></thead>
        <tbody>
          <tr v-for="ct in cuts" :key="ct.id">
            <td>{{ ct.id }}</td><td>{{ ct.inspect_lot_id }}</td><td>{{ ct.firing_id }}</td>
            <td>{{ ct.bay_code }}</td><td class="tag-bad">{{ ct.cut_qty }}</td><td>{{ ct.operator }}</td>
          </tr>
          <tr v-if="!cuts.length"><td colspan="6" class="muted">暂无废品冲减记录</td></tr>
        </tbody>
      </table>
    </div>`,
  });
}
