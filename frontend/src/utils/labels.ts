export const ORDER_STATUS: Record<string, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  approved: { label: '已审核', color: 'blue' },
  partial: { label: '部分完成', color: 'orange' },
  completed: { label: '已完成', color: 'green' },
  closed: { label: '已关闭', color: 'purple' },
  cancelled: { label: '已作废', color: 'red' },
}

export const MOVE_TYPE_COLORS: Record<string, string> = {
  purchase_in: 'green', sales_return_in: 'cyan', adjust_in: 'lime',
  sales_out: 'blue', purchase_return_out: 'orange', adjust_out: 'gold',
  transfer_in: 'geekblue', transfer_out: 'geekblue', count_in: 'lime', count_out: 'volcano', cost_adjust: 'purple',
}

export const ROLE_COLORS: Record<string, string> = {
  admin: 'magenta', manager: 'purple', sales: 'blue', purchaser: 'cyan', warehouse: 'gold', finance: 'green',
}

export const ACCOUNT_TYPES: Record<string, string> = { bank: '银行账户', cash: '现金', other: '其他' }
export const PAY_METHODS = ['银行转账', '银行承兑汇票', '商业承兑汇票', '现金', '微信', '支付宝', '其他']
export const ADJ_REASONS: Record<string, string> = { opening: '期初库存', count: '盘点调整', damage: '报损', other: '其他调整' }
