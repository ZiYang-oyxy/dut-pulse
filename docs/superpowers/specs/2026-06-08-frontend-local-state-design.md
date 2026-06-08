# 前端本地状态持久化 + 个人标签

- 日期:2026-06-08
- 范围:仅前端(`frontend/`),后端 0 改动
- 关键词:localStorage、URL 优先、个人标签、客户端过滤

## 1. 目标

1. **筛选状态持久化**:Dashboard 的 `window / state / category / group / q / sort / sortDir` 写入 localStorage,每个浏览器独立。下次打开默认恢复上次状态。
2. **个人标签 (per-browser)**:支持本地新建、删除标签,把标签绑到 host;FilterBar 中的 `tag` 下拉改为本地标签源。
3. **后端零改动**:host 表的 tag 字段、CLI、`/api/facets.tags`、`/api/hosts?tag=...` 全部保留,只是前端 UI 不再展示 / 不再调用。

## 2. 非目标

- 跨标签页 / 跨设备同步(后期再说,YAGNI)。
- 标签管理页(增删走 FilterBar 下拉 + HostTable hover popover 即可)。
- 把后端标签和本地标签合并展示(用户已确认只显示本地标签)。
- 服务端持久化个人标签(纯本地)。

## 3. URL ↔ localStorage 优先级

| 场景 | 行为 |
|---|---|
| URL 完全无任何已知筛选参数 | 整体从 localStorage 恢复 → `replaceState` 写回 URL |
| URL 含任何已知筛选参数 | URL 优先;URL 缺失的字段(如只带 `?window=7d`)从 localStorage 补齐 |
| 用户改筛选 | 写 URL(已有逻辑);**额外** `saveFilters(paramsFromSearch(sp))` 写回 localStorage |

唯一可信源仍是 URL。localStorage 只是"恢复种子"。

## 4. 存储 schema

```text
dut-pulse:filters:v1
  → { window, state[], category[], group[], q, sort, sortDir, localTags[] }

dut-pulse:host-tags:v1
  → { [hostId: number]: string[] }   // host → 已绑标签名数组

dut-pulse:tag-catalog:v1
  → string[]                          // 所有创建过的标签名(去重排序)
```

- 全部 `:v1` 后缀,后续 schema 升级直接换 `:v2`,旧 key 不读。
- 写入用 try/catch 兜 `QuotaExceededError`,失败时 console.warn 不抛。
- `localTags` 是**当前选中的本地标签筛选**,与 `tag-catalog`(候选清单)分开。
- `localTags` **不进 URL**(URL 不携带本地状态)—— 仅在 localStorage,刷新仍恢复。

## 5. 本地标签过滤的实现

后端不知道本地标签,不能传 `?tag=` 给后端。流程:

1. `listHosts()` 调用**剥掉 localTags**,只传 window/state/category/group/q/sort 给后端。
2. 拿到 hosts 后,若 `localTags` 非空,在客户端再过一遍:
   ```ts
   hosts.filter(h => localTags.every(t => (hostTags[h.id] ?? []).includes(t)))
   ```
3. **分页副作用**:本地标签筛选时,后端 total 不再准确。简化处理:`localTags` 非空时,前端把 `limit` 调到一个足够大的值(例如 10000)一次性拿;实际部署主机数百台,无压力。total 显示用前端过滤后的长度。
4. `localTags` 为空时,行为与现状完全一致(走后端分页)。

## 6. 组件改动

| 文件 | 改动 |
|---|---|
| `lib/localStore.ts` **新增** | `loadFilters` / `saveFilters` / `loadHostTags` / `setHostTags(hostId, tags)` / `loadTagCatalog` / `addTag(name)` / `removeTag(name)`(连锁清理 hostTags + filters.localTags)。所有写操作发 `window` 事件 `dut-pulse:store-changed` 供 `useSyncExternalStore` 订阅。 |
| `lib/filters.ts` | `paramsFromSearch` 不变(URL 内不放 localTags);新增 `mergeFromStore(sp, stored)` 合并规则。 |
| `App.tsx` | 顶层 `useEffect`:首屏判断 URL 是否有已知筛选参数,无则 `setSearchParams(searchFromParams(stored))`;`useEffect([sp])` 内 `saveFilters(...)` 写回。 |
| `pages/DashboardPage.tsx` | 1) `tagOptions` 从 `loadTagCatalog()` 经 `useSyncExternalStore` 取,**不再用 `facets.tags`**;2) `localTags` 从 store 读,合并到客户端过滤;3) 当 `localTags` 非空时把 `params.limit` 设为 10000。 |
| `components/FilterBar.tsx` | `tag` MultiSelect 底部加 "+ 新建标签" 输入条;每个候选项右侧有 `✕` 删除按钮(确认弹窗后执行 `removeTag`)。 |
| `components/HostTable.tsx` | 主机名右侧渲染该 host 的本地标签 chip;行 hover 时右侧出现 ✎ 图标,点击打开 `<TagEditor>` popover(锚定在 ✎)。 |
| `components/TagEditor.tsx` **新增** | 弹层组件:已有标签复选框、底部 "+ 新建标签" 输入框、点击外部关闭。受 `host: HostRow` 控制,不维护内部 host id 状态。 |
| `pages/HostDetailPage.tsx` | 顶部信息区内联放置 `<TagEditor host={host}/>`(常驻显示,不需要 hover)。 |
| `lib/api.ts` | **不动**(后端无变化)。`getFacets().tags` 仍存在但 Dashboard 不再使用,保留给未来。 |
| `types.ts` | 无新增(本地数据不进 API 类型)。 |

## 7. 删除连锁

- `removeTag('调试中')`:
  1. catalog 移除;
  2. 遍历 hostTags,过滤掉该标签(空数组的 host 删 key);
  3. filters.localTags 若含该项则移除;
  4. 触发 store-changed 事件 → 订阅组件刷新。
- 单 host 解绑某标签:仅修改 `hostTags[hostId]`。

## 8. 数据流图

```mermaid
flowchart TB
  subgraph Browser
    URL[URL ?param=...]
    LS[(localStorage<br/>filters / hostTags / tag-catalog)]
    App[App.tsx<br/>首屏合并 + 改动写回]
    Dash[DashboardPage<br/>FilterBar / HostTable]
    Editor[TagEditor popover]
  end
  API[/api/hosts/]

  URL -->|paramsFromSearch| App
  LS -->|loadFilters / loadHostTags / loadTagCatalog| App
  App -->|setSearchParams 首屏恢复| URL
  Dash -->|listHosts 不带 localTags| API
  API --> Dash
  Dash -->|客户端过滤 by localTags| Dash
  Editor -->|setHostTags / addTag| LS
  LS -.store-changed event.-> Dash
  Dash -->|saveFilters on sp change| LS

  classDef store fill:#6C9BD2,stroke:#5B8AC1,color:#fff
  classDef ui fill:#7EC699,stroke:#6DB588,color:#fff
  classDef ext fill:#B0B5BD,stroke:#9FA4AC,color:#fff
  class URL,LS store
  class App,Dash,Editor ui
  class API ext
```

## 9. 测试计划

| 文件 | 用例 |
|---|---|
| `lib/localStore.test.ts` | 读写往返、Quota 异常 swallow、`removeTag` 连锁清理(catalog / hostTags / filters.localTags) |
| `lib/filters.test.ts` | `mergeFromStore`:URL 优先 / URL 空时整体恢复 / URL 部分时补齐 |
| `App.test.tsx` | 首屏三种场景(无参数 / 部分参数 / 全参数);改 sp 后 localStorage 被写回 |
| `components/TagEditor.test.tsx` | 勾选触发 setHostTags、新建触发 addTag、外部点击关闭 |
| `components/FilterBar.test.tsx`(已有,扩展) | tag 下拉显示 catalog;新建输入触发 addTag;✕ 删除触发 removeTag |
| `pages/DashboardPage.test.tsx`(已有,扩展) | localTags 非空时:limit=10000、客户端过滤生效、不传 `tag` 给 API |

后端测试:不动。

## 10. 兼容与回滚

- 升级即生效,首次打开 localStorage 为空 → 行为退化为现状(URL 驱动)。
- 用户清浏览器数据 → 全部恢复出厂(无副作用)。
- 后端任何时候都可以独立部署,与本特性无耦合。
- 回滚:revert 前端 commit 即可,不涉及 DB 迁移。

## 11. 风险

| 风险 | 缓解 |
|---|---|
| host id 在后端 reseed 后变化,导致 hostTags 错绑 | 文档说明;hostTags 是 best-effort 本地数据,丢失可接受 |
| localStorage 配额(5MB)用尽 | try/catch 兜 Quota,console.warn,UI 不阻塞 |
| 客户端过滤 + 大主机数 | 设硬上限 limit=10000;超出后续再做服务端字段 |
| 多标签页编辑标签互相覆盖 | 暂不处理(非目标);后续可挂 `storage` 事件 |
