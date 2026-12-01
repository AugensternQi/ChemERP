# ChemERP V0.3 演示指南 (Demonstration guide)

> 全部演示数据均为虚构（公司名带“示例·”前缀），SDS/COA 等 PDF 为合成文件，**不得用于实际作业**。
> All demo data and documents are synthetic.

## 1. 启动 Start

Prerequisites: PostgreSQL 16 on `localhost:5432` with role `chemerp`/`chemerp` and databases `chemerp`, `chemerp_test`;
Python 3.12; Node 20+.

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.seed --reset      # drops & recreates the dev schema, migrates, loads demo data (~20 s)
.venv/bin/uvicorn app.main:app --port 8000
```

```bash
cd frontend
npm install
npm run dev                                # http://localhost:5173
```

Reset the demo to a clean state at any time with `python -m app.seed --reset` (dev database only). Uploaded files are
stored in `backend/var/attachments/` (not in git).

Docker alternative (written, not yet executed on the dev machine): `cp .env.example .env && docker compose up --build`.

## 2. 演示账号 Demo accounts — 企业编码 `demo`, 密码 `demo1234`

| 用户 | 角色 | 能看到 / 能做 |
|---|---|---|
| admin | 系统管理员 | 全部功能、用户、系统参数 |
| boss | 总经理 | 审核、利润、全部报表、合同生效、信用超额审批 |
| sales1 / sales2 | 销售员 | 自己客户的询价/报价/订单/合同、销售价格；无成本与利润 |
| buyer | 采购员 | 采购、供应商报价与比价、采购需求（无销售价格与利润）、费用补录、SDS/资质 |
| wh | 仓管员 | 收发货、调拨、盘点、批次冻结/解冻、运单与签收；无价格与成本 |
| fin | 财务 | 应收应付、收付款、发票、回款分析、利润报表 |

Tip: show the same sales order as **boss**, **wh** and **buyer** to demonstrate price / cost / profit visibility.

## 3. 演示路线 Suggested walkthrough (≈ 30 min)

### A. 工作台与风险预警（boss）
1. 工作台: 近30天销售额、确认毛利（不含税）/含税价差/运费后贡献、应收逾期、库存金额。
2. 经营预警 → “全部” → **经营分析 › 风险预警**: 低毛利/亏损订单、逾期应收、交货逾期、运输异常与签收差异、批次过期/冻结、
   证照到期、未关闭质量投诉。点击任意条目跳转到处理页面。

### B. 询价 → 报价 → 订单 → 合同（sales1, then boss）
1. 销售管理 › 客户询价: 三条询价（老客户、潜在客户、已丢单含原因）。打开 XJ…-0001 → 已关联报价。
2. 销售报价: 一条“已发送”（星河涂料）、一条“已过期”（不能转单）、一条“已转订单”。打开有效报价 → **打印/PDF** → **转销售订单**
   → 生成草稿销售订单（价格与单位原样带入）。
3. 销售合同: “2027年度溶剂供货框架合同” 生效中，已生成一张订单；合同扫描件可在附件中上传。新建销售订单时可选择“依据合同”。

### C. 采购：比价、以销定采、直发、费用补录（buyer）
1. 采购管理 › 供应商报价: 冰醋酸三家报价 → **经营分析 › 采购与比价** → 选择“冰醋酸”：有效报价、最近成交价、加权均价，最优标记。
2. 采购需求（以销定采）: 只显示数量、客户与交期，**不显示销售价格**；点击“生成采购单”。
3. 已有以销定采订单：到货后自动为对应销售订单**锁库**（库存管理 › 锁库记录，来源“以销定采到货”）。
4. 直发订单：供应商直送客户，一次确认同时生成入库与出库（虚拟仓不出现在库存查询中）。
5. 采购管理 › 费用补录单: 运费发票后到 → 仍在库部分调增批次成本，已售部分计入销售成本。在任意入库单行点“补录费用”可再演示。

### D. 库存：批次、锁库、调拨、盘点、追溯（wh）
1. 库存查询: 现存 / 预留 / 其中锁库 / 冻结 / 可用 / 在途。
2. 批次管理: 有效期（已过期、即将到期标记）、冻结原因；过期或冻结批次**不能销售出库**（FEFO 自动跳过）。
3. 库存调拨: 已有一张移库到嘉兴危化品库的调拨单；新建调拨时锁定库存不能调出。
4. 库存盘点: 一张“盘点中”的盘点单 → 未录入行按账面填充 → 修改一行 → 过账 → 盘盈/盘亏自动入账。
5. 批次追溯: 选择商品+批号 → 来源供应商与入库单、去向客户与出库单、COA/SDS、质量投诉、批次流水。

### E. 物流与单据打印（wh）
1. 物流管理 › 发货跟踪: 待发运 / 运输中 / 已签收 / 异常 / 签收差异。
2. 打开“签收差异”的运单: 签收数量少一桶，提示办理退货；签收回单 PDF 附件。
3. 打开待发运运单 → 发车 → 签收回单（可录入实际签收数量）。危化品不能派普通车辆；资格证过期的司机（示例司机乙）不能派车。
4. 销售订单 › 出库单行 › **送货单**: 订单数量（含换算）/ 本次实发 / 结算数量 / 批号 / 包装件数；仓库联不含价格，
   销售可勾选“显示价格（客户联）”；**下载 PDF**（服务器生成，中文字体内置）。

### F. 化学品合规与质量投诉（buyer / sales1 / wh）
1. 质量合规 › 合规预警: 证照即将到期/已过期、SDS 待复审、批次过期、未关闭投诉、运输资质到期。
2. 化学品文件: 每个危化品有 SDS（含合成 PDF），部分批次有 COA（检测结果）；新登记 SDS 会自动把旧版本标为“已替代”。
3. 资质证照: 供应商危化品经营许可证、客户营业执照、本公司许可证。
4. 质量投诉: 一条“调查中”的严重投诉（批次已冻结）→ 影响范围列出所有收到该批次的客户与剩余库存 → 填写原因、措施、处理结果 →
   处理完成 → 关闭。冻结批次只能由仓管/总经理解冻。

### G. 经营分析（boss / fin）
- 销售分析（日/周/月，接单 vs 出库，毛利）、盈利分析（按商品/客户/业务员/分类，点击行查看来源单据）、业务员绩效
  （收入、毛利、回款、逾期、报价转化）、库存分析（周转率、呆滞库存、任意日期库存估值）、回款分析（回款/销售、DSO）、应收账龄。

## 4. 已知演示注意事项 Notes
- 系统日期按 Asia/Shanghai；演示数据相对“今天”生成，每次重置日期会变化。
- 浏览器自动化测试（Playwright）会在演示租户中新增单据；演示前建议重新 `--reset`。
- 规则中标注 Provisional 的部分（容差、成本分摊、权限矩阵、资质是否阻断交易等）需与客户确认，见 `docs/DECISIONS.md`。
