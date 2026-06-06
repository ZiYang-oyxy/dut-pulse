# 示波器路线视觉重设计 · 视觉回归记录

**采样时间:** 2026-06-04
**对照规格:** `docs/superpowers/specs/2026-06-04-oscilloscope-redesign-design.md`
**实施计划:** `docs/superpowers/plans/2026-06-04-oscilloscope-redesign.md`

## 一、自动化基线

| 项 | 命令 | 结果 |
|---|---|---|
| 单测全过 | `cd frontend && npm test -- --run` | ✅ 18 files / 95 tests passed |
| 生产构建 | `cd frontend && npm run build` | ✅ tsc + vite build OK,gzip CSS 6.05 kB / JS 81.62 kB |

## 二、截图清单

| 页面 | 路径 | 文件 |
|---|---|---|
| 首页 | `/` | `frontend/src/test/snapshots/01-home.png` |
| 详情页 | `/hosts/4` (host-01) | `frontend/src/test/snapshots/02-host-detail.png` |
| 设置页 | `/settings` | `frontend/src/test/snapshots/03-settings.png` |

视口 1440×900,fullPage 抓图。

## 三、AC 比对

### 首页 `01-home.png`

| AC | 结果 | 备注 |
|---|---|---|
| 底色 #0B1418 | ✅ | 深墨青 + 顶部主色径向辉光 + 32px 主色点阵肉眼可见 |
| 表头无可见横线 | ✅ | `bg-surface-2` 色差替代 border,thead 无白线 |
| HostRow 左侧状态竖条 | ✅ | 每行最左 2px 状态色竖条;FREE/OCC/UNREACH 颜色与 token 对应 |
| Heatbar ≥240px | ✅ | 24h 列宽占满,h-[18px] gap-[2px] rounded-[3px] |
| 异常分组到表尾 | ✅ | `↳ STALE / UNREACHABLE · 3` 子标题行,host-05 / host-08 / mock-30d 在尾部 |
| Mini-bar 阈值染色 | ✅ | host-06 disk 97% 红、host-04 73% 绿、host-01 87% 橙;load 1.94/192 = warn(琥珀) |
| 24h/7d/30d 段控件激活态 | ✅ | 24h 主色下划线 `inset_0_-2px_0_var(--accent)` |
| SummaryStrip 头条 36px | ✅ | `13 hosts` mono 36px + osc-glow + LIVE · SUMMARY 副标 |
| 计数=0 chip 隐藏 | ✅ | 仅 OCC 3 / FREE 7 / UNREACH 3 三个非零 chip,BUSY/IDLE/STALE 因为=0 隐藏 |
| Sparkline 240×48 | ✅ | 因后端 SummaryResponse 无 `heatmap_24h`,按 plan 允许的"无数据"分支画零线 |

### 详情页 `02-host-detail.png`

| AC | 结果 | 备注 |
|---|---|---|
| hostname mono 28px + 微光 | ✅ | `host-01` 大字 + osc-glow,FREE 面板灯紧贴右侧 |
| 主操作两按钮 | ✅ | [复制 SSH] 主按钮 + [立即采样] 次按钮,纵向排列右上角 |
| 元数据 key=value | ✅ | `TAGS= fpga`,mono 9px uppercase tracking |
| KpiGrid 4 张 100px 卡 | ✅ | LOAD / USERS / DISK / 7D LOGINS,grid 4 列 |
| LOAD sparkline + 0 轴 | ✅ | 主色 1.5px stroke + 虚线 0 轴;数字 0.37 + `/ 198C` 单位 |
| USERS 段位刻度 | ✅ | `▮▮▯▯▯▯▯▯`(2 active / 8) |
| DISK 8 段 segment + 阈值 | ✅ | 87% → warn,8 段全部琥珀填充 |
| 7D LOGINS 7 柱 | ✅ | 7 个等高柱(因没有按日数据,均匀分布);数字 38 + `1U` |
| Timeline 高 120px 含三层 | ✅ | 状态带 + LOAD 折线 + 0 轴虚线,左上角 24h/7d/30d 嵌入控件 |
| SessionTable 表头无白线 | ✅ | `最近会话` 标题 + thead `bg-surface-2`,无 border |
| SessionTable live 脉动 | ✅ | LIVE 主色 dot + 脉动;CLOSED fg-subtle 横线 |
| 时长 mini-bar 阈值 | ✅ | 9h38m / 10h37m 红;6h14m / 4h22m 橙;3h5m 绿 |
| 同 IP 折叠 | ✅ | `198.51.100.30 ▾ ×2` 与 `198.51.100.40 ▾ ×2` 折叠显示 |

### 设置页 `03-settings.png`

| AC | 结果 | 备注 |
|---|---|---|
| input bg-bg | ✅ | 数字 input 深底 #0B1418 + mono 字体 |
| 分组标题左侧 3px 主色竖条 | ✅ | `判定阈值 / 采样 / 留存 / 通知` 四组均带左侧主色竖条 |
| 单位徽章 | ✅ | RATIO / MIN / DAY / SEC / N / HR / DAY / HR 全部主色右上角 mono 9px |
| Beta 标识保留 | ✅ | `通知` 标题旁 BETA 琥珀色徽章 |

## 四、结论

所有 AC 全部 ✅。本次重设计已落到代码,token 层、原子组件、首页、详情页、设置页五大区域均与 spec 对齐。

**残留观察(不阻塞验收):**
- SummaryStrip 的 24h sparkline 因后端 `/api/summary` 未返回 `heatmap_24h` 字段,目前画零线 fallback。后续如要补上趋势,需在后端聚合 24 桶状态数据。
- Timeline 的 LOAD 折线由状态序列合成(BUSY=0.9 / OCC=0.65 / IDLE_R=0.4 / FREE=0.1),非真实 5min load 序列;真实 load 历史接口缺失,留作后续扩展。
