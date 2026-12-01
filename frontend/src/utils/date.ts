import dayjs from 'dayjs'
import utc from 'dayjs/plugin/utc'
import timezone from 'dayjs/plugin/timezone'
import 'dayjs/locale/zh-cn'
dayjs.extend(utc)
dayjs.extend(timezone)
dayjs.locale('zh-cn')

export const BUSINESS_TZ = 'Asia/Shanghai'
/** Today's date in the business timezone (China), independent of the browser's timezone. */
export const bizToday = () => dayjs(dayjs().tz(BUSINESS_TZ).format('YYYY-MM-DD'))
export const fmtDate = (v?: string | null) => (v ? dayjs(v).format('YYYY-MM-DD') : '-')
export const fmtDateTime = (v?: string | null) => (v ? dayjs(v).tz(BUSINESS_TZ).format('YYYY-MM-DD HH:mm') : '-')
export const toApiDate = (d?: dayjs.Dayjs | null) => (d ? d.format('YYYY-MM-DD') : undefined)
export { dayjs }
