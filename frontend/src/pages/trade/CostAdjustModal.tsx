import { Alert, Col, DatePicker, Input, Modal, Row, message } from 'antd'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { http, newIdemKey, notifyError } from '../../api/client'
import { type ChargeRow, CustomerCharges, PayableCharges, chargesValid, customerPayload, payablePayload } from '../../components/charges'
import { useCan } from '../../store/auth'
import { bizToday, toApiDate } from '../../utils/date'

/** 费用补录: freight / handling invoices that arrive after a receipt or shipment was posted. */
export function CostAdjustModal({ docType, doc, open, onClose }: { docType: 'purchase_receipt' | 'sales_shipment'; doc: any; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const can = useCan()
  const [pay, setPay] = useState<ChargeRow[]>([])
  const [cust, setCust] = useState<ChargeRow[]>([])
  const [date, setDate] = useState(bizToday())
  const [remark, setRemark] = useState('')
  const [busy, setBusy] = useState(false)
  const key = useRef(newIdemKey())
  const isRc = docType === 'purchase_receipt'
  useEffect(() => { if (open) { key.current = newIdemKey(); setPay([]); setCust([]); setRemark(''); setDate(bizToday()) } }, [open])
  const submit = async () => {
    const p = payablePayload(pay), c = customerPayload(cust)
    if (!p.length && !c.length) return message.error('请录入费用')
    if (!chargesValid(pay) || !chargesValid(cust)) return message.error('费用金额无效')
    if (!isRc && p.some((x) => !x.supplier_id)) return message.error('出库运费请选择承运商')
    setBusy(true)
    try {
      const { data } = await http.post('/cost-adjustments', { doc_type: docType, doc_id: doc.id, biz_date: toApiDate(date), remark, charges: p, customer_charges: c },
        { headers: { 'Idempotency-Key': key.current } })
      message.success(isRc ? `已补录 ${data.doc_no}：计入库存 ¥${data.inventory_amount}，计入销售成本 ¥${data.cogs_amount}` : `已补录 ${data.doc_no}`)
      qc.invalidateQueries()
      onClose()
    } catch (e) { notifyError(e) } finally { setBusy(false) }
  }
  if (!doc) return null
  return (
    <Modal open={open} onCancel={onClose} onOk={submit} confirmLoading={busy} width={860} destroyOnHidden okText="确认补录"
      title={`费用补录 · ${isRc ? '入库单' : '出库单'} ${doc.doc_no}`}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title={isRc
        ? '费用按金额/数量分摊到入库明细：仍在库的部分调增该批次库存成本，已售出或已退货部分直接计入本期销售成本。原入库单不变，生成独立的费用补录单。'
        : '我方承担的运费计入该订单运费（减少贡献利润）并生成应付；向客户收取的部分生成单独应收。原出库单不变。'} />
      <Row gutter={12} style={{ marginBottom: 8 }}>
        <Col span={8}><DatePicker value={date} onChange={(d) => d && setDate(d)} style={{ width: '100%' }} /></Col>
        <Col span={16}><Input placeholder="备注（如：运费发票号）" value={remark} onChange={(e) => setRemark(e.target.value)} /></Col>
      </Row>
      <PayableCharges value={pay} onChange={setPay} allocate={isRc} title="我方承担" payeeLabel={isRc ? '收款方（默认本供应商）' : '承运商（供应商）'}
        hint={isRc ? '生成应付，按金额或数量分摊' : '生成对承运商的应付'} />
      {!isRc && can('sales:price') && <CustomerCharges value={cust} onChange={setCust} />}
    </Modal>
  )
}
