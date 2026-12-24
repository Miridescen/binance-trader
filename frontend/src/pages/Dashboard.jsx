import { useEffect, useMemo, useState } from 'react'
import { Row, Col, Table, Spin, Button, Select, Switch, InputNumber, message, Modal } from 'antd'
import { ReloadOutlined, WalletOutlined, DollarOutlined, FireOutlined, LineChartOutlined } from '@ant-design/icons'
import axios from 'axios'
import { PnlCell, Num, Chip, Panel, PageHeader, Stat } from '../components/ui'
import { pnlColor, pnlTone, fmtSigned } from '../lib/fmt'

// ── 按周期分组的列（实盘 batch）──
const batchColumns = [
  {
    title: '开仓时间',
    dataIndex: 'open_time_short',
    key: 'open_time',
    width: 110,
    sorter: (a, b) => (a.open_time_key || '').localeCompare(b.open_time_key || ''),
    defaultSortOrder: 'descend',
    render: v => <span className="num" style={{ fontWeight: 500 }}>{v}</span>,
  },
  {
    title: '平仓',
    dataIndex: 'close_time_short',
    key: 'close_time',
    width: 104,
    render: v => v ? <span className="num muted" style={{ whiteSpace: 'nowrap' }}>{v}</span> : <Chip tone="blue">持仓中</Chip>,
  },
  { title: '笔', dataIndex: 'n', key: 'n', width: 44, align: 'right' },
  {
    title: '毛PnL',
    dataIndex: 'gross_pnl',
    key: 'gross_pnl',
    width: 84, align: 'right',
    render: v => <PnlCell value={v} />,
    sorter: (a, b) => (a.gross_pnl || 0) - (b.gross_pnl || 0),
  },
  {
    title: '手续费',
    dataIndex: 'commission',
    key: 'commission',
    width: 80, align: 'right',
    render: v => <PnlCell value={v} digits={3} />,
  },
  {
    title: '资金费',
    dataIndex: 'funding',
    key: 'funding',
    width: 78, align: 'right',
    render: v => <PnlCell value={v} digits={3} />,
  },
  {
    title: '净PnL',
    dataIndex: 'net_pnl',
    key: 'net_pnl',
    width: 84, align: 'right',
    render: v => <PnlCell value={v} />,
    sorter: (a, b) => (a.net_pnl || 0) - (b.net_pnl || 0),
  },
]

// ── 实时持仓表的列 ──
const positionColumns = [
  { title: '币种', dataIndex: 'symbol', key: 'symbol', width: 110,
    render: v => <span style={{ fontWeight: 600 }}>{v}</span> },
  { title: '入场价', dataIndex: 'entry_price', key: 'entry_price', width: 92, align: 'right',
    render: v => <Num value={v} digits={4} /> },
  { title: '标记价', dataIndex: 'mark_price', key: 'mark_price', width: 92, align: 'right',
    render: v => <Num value={v} digits={4} /> },
  { title: '数量', dataIndex: 'position_amt', key: 'position_amt', width: 80, align: 'right',
    render: v => <span className="num">{v}</span> },
  {
    title: '盈亏', dataIndex: 'unrealized_pnl', key: 'unrealized_pnl', width: 80, align: 'right',
    render: v => <PnlCell value={v} />,
    sorter: (a, b) => (a.unrealized_pnl || 0) - (b.unrealized_pnl || 0),
  },
  {
    title: 'ROE', dataIndex: 'roe_pct', key: 'roe_pct', width: 78, align: 'right',
    render: v => v == null ? '-' : <PnlCell value={v} suffix="%" />,
  },
]

// 按 (open_anchor, side) 分组聚合成 batch（open_anchor 是周期 :30 整点，稳定）
function groupBatches(rows, sideFilter) {
  const filtered = rows.filter(r => r.side === sideFilter)
  const map = new Map()
  for (const r of filtered) {
    const k = (r.open_anchor || r.open_time || '').slice(0, 16)
    if (!map.has(k)) map.set(k, [])
    map.get(k).push(r)
  }
  const batches = []
  for (const [open_time_key, items] of map) {
    const closedItems = items.filter(r => r.close_time)
    const gross = items.reduce((a, r) => a + (parseFloat(r.unrealized_pnl) || 0), 0)
    const comm = items.reduce((a, r) =>
      a + (parseFloat(r.open_commission) || 0) + (parseFloat(r.close_commission) || 0), 0)
    const fund = items.reduce((a, r) => a + (parseFloat(r.funding_fee) || 0), 0)
    const net = gross + comm + fund
    const closeTimes = items.map(r => r.close_time).filter(Boolean)
    const closeTime = closeTimes.length ? closeTimes.sort().slice(-1)[0] : null
    batches.push({
      key: open_time_key,
      open_time_key,
      open_time_short: open_time_key.slice(5),
      close_time_short: closeTime ? closeTime.slice(5, 16) : null,
      all_closed: closedItems.length === items.length,
      n: items.length,
      gross_pnl: gross,
      commission: comm,
      funding: fund,
      net_pnl: net,
    })
  }
  return batches
}

const sumPnl = arr => arr.reduce((a, p) => a + (parseFloat(p.unrealized_pnl) || 0), 0)

// ── 开关胶囊：自动开单 / 组内止损 ──
function SwitchChip({ label, checked, disabled, onChange, alert }) {
  return (
    <span className={`switch-chip ${alert ? 'alert' : ''}`}>
      {label}
      <Switch size="small" checked={checked} disabled={disabled} onChange={onChange} />
    </span>
  )
}

// ── 24h 仓位倍数：看板可调，只影响下一组（上下限与止盈/止损系数都来自 /api/size_mult_24h，前端不另写）──
function SizeMultChip({ info, balance, onSaved }) {
  const [draft, setDraft] = useState(null)   // null = 弹窗关闭
  const [saving, setSaving] = useState(false)
  const valid = info && Number.isInteger(draft) && draft >= info.min && draft <= info.max
  const sl = valid ? draft * info.sl_per_unit : 0

  const save = async () => {
    setSaving(true)
    try {
      await axios.post('/api/size_mult_24h', { value: draft })
      message.success(`已改为 ${draft} 倍，下一次 00:30 开仓生效（当前持仓不变）`)
      setDraft(null)
      onSaved()
    } catch (e) {
      message.error(e.response?.data?.error || '保存失败，请重试')
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <span className="switch-chip">
        下组倍数 {info ? `${info.next.mult}x` : '—'}
        <Button size="small" type="link" style={{ padding: '0 4px' }} disabled={!info}
          onClick={() => setDraft(info.next.mult)}>调整</Button>
      </span>
      <Modal title="调整 24h 仓位倍数" open={draft !== null} onCancel={() => setDraft(null)} onOk={save}
        okText="确认修改" cancelText="取消" confirmLoading={saving}
        okButtonProps={{ disabled: !valid || draft === info?.next.mult }}>
        {info && (
          <>
            <p>
              倍数（{info.min}～{info.max} 的整数）：{' '}
              <InputNumber min={info.min} max={info.max} precision={0} value={draft} onChange={v => setDraft(v ?? 0)} />
            </p>
            {valid && (
              <ul style={{ paddingLeft: 18, lineHeight: 1.9 }}>
                <li>每单保证金 {info.margin_per_pos * draft}U，{info.top_n} 单共 {info.margin_per_pos * info.top_n * draft}U（名义 {info.margin_per_pos * info.top_n * info.leverage * draft}U）</li>
                <li>整组止盈 +{draft * info.tp_per_unit}U，止损 −{sl}U</li>
                {balance > 0 && <li>止损一次约占账户余额 {(sl / balance * 100).toFixed(1)}%</li>}
              </ul>
            )}
            <p className="muted">只对下一次开仓生效；{info.current ? `当前持仓仍按 ${info.current.mult} 倍的止盈止损线执行。` : '当前无持仓。'}</p>
          </>
        )}
      </Modal>
    </>
  )
}

// ── 账户头卡：名称 + 策略说明 + 开关 + 余额/保证金/浮盈 ──
function AccountHeader({ tag, tagTone, name, note, rt, switches, switchesLoaded, toggleSwitch, switchKey, slKey, slLabel, psKey, psLabel, btcKey, btcLabel, extraChip, extraStat }) {
  const configured = rt?.configured !== false
  const hasError = configured && rt?.error
  const positions = rt?.positions || []
  const losers = positions.filter(p => p.side?.includes('跌幅'))
  const floating = sumPnl(losers)

  return (
    <Panel
      flush
      title={<><Chip tone={tagTone}>{tag}</Chip>{name}</>}
      subtitle={note}
      extra={
        <>
          <SwitchChip label="自动开单" checked={switches[switchKey] !== false} disabled={!switchesLoaded}
            alert={switches[switchKey] === false} onChange={v => toggleSwitch(switchKey, v, 'open')} />
          <SwitchChip label={slLabel} checked={switches[slKey] === true} disabled={!switchesLoaded}
            alert={switches[slKey] === true} onChange={v => toggleSwitch(slKey, v, 'sl')} />
          {psKey && (
            <SwitchChip label={psLabel} checked={switches[psKey] === true} disabled={!switchesLoaded}
              alert={switches[psKey] === true} onChange={v => toggleSwitch(psKey, v, 'ps')} />
          )}
          {btcKey && (
            <SwitchChip label={btcLabel} checked={switches[btcKey] === true} disabled={!switchesLoaded}
              alert={switches[btcKey] === true} onChange={v => toggleSwitch(btcKey, v, 'btc')} />
          )}
          {extraChip}
        </>
      }
    >
      {!configured ? (
        <div className="muted" style={{ padding: 16 }}>未配置密钥（.env.sub24h）</div>
      ) : hasError ? (
        <div style={{ padding: 16, color: pnlColor(-1) }}>查询失败：{String(rt.error).slice(0, 60)}</div>
      ) : (
        <div className={`stat-strip${extraStat ? ' stat-strip-4' : ''}`}>
          <Stat icon={<WalletOutlined />} label="账户余额" unit="U"
            value={<Num value={rt?.balance ?? 0} digits={2} />} />
          <Stat icon={<DollarOutlined />} label="保证金占用" unit="U" tone={rt?.margin_used > 0 ? 'brand' : undefined}
            value={<Num value={rt?.margin_used ?? 0} digits={2} />} />
          <Stat icon={<FireOutlined />} label="持仓浮盈" unit="U" tone={losers.length ? pnlTone(floating) : 'flat'}
            value={losers.length ? fmtSigned(floating) : '—'}
            hint={`${losers.length} 笔持仓中`} />
          {extraStat}
        </div>
      )}
    </Panel>
  )
}

// ── 实时持仓（跌幅榜-空）+ 一键平仓 ──
function PositionsBlock({ rt, strategyKey, accountLabel }) {
  const positions = (rt?.positions || []).map((p, i) => ({ ...p, key: i }))
  const losers = positions.filter(p => p.side?.includes('跌幅'))
  const others = positions.filter(p => !p.side?.includes('跌幅') && !p.side?.includes('涨幅'))

  const doForceClose = () => {
    Modal.confirm({
      title: '一键平仓确认',
      okText: '确认市价平仓',
      okType: 'danger',
      cancelText: '取消',
      content: `将立即市价平掉「${accountLabel}」当前 ${losers.length} 个持仓（跌幅榜-空）。此操作不可撤销，平仓原因记为「一键平仓」。确认？`,
      onOk: () => axios.post('/api/force_close', { key: strategyKey })
        .then(() => message.success('已发出平仓指令，约 30 秒内执行；稍后点“刷新全部”查看'))
        .catch(() => message.error('下达失败，请重试')),
    })
  }

  return (
    <Panel
      flush
      title="实时持仓"
      subtitle={`${positions.length} 笔`}
      extra={
        <Button size="small" danger disabled={losers.length === 0} onClick={doForceClose}>
          一键平仓
        </Button>
      }
    >
      <div className="sub-head">
        <Chip tone="cyan">跌幅榜-空</Chip>
        <span>{losers.length} 笔</span>
        <span className="kv-inline">浮盈 <PnlCell value={sumPnl(losers)} /></span>
      </div>
      <Table
        columns={positionColumns}
        dataSource={losers}
        pagination={false}
        scroll={{ x: 'max-content' }}
        size="small"
        rowClassName={r => (r.unrealized_pnl > 0 ? 'row-profit' : r.unrealized_pnl < 0 ? 'row-loss' : '')}
        locale={{ emptyText: '无持仓' }}
      />
      {others.length > 0 && (
        <>
          <div className="sub-head"><Chip tone="grey">其他</Chip><span>{others.length} 笔</span></div>
          <Table columns={positionColumns} dataSource={others} pagination={false}
            scroll={{ x: 'max-content' }} size="small" />
        </>
      )}
    </Panel>
  )
}

// ── 24h「BTC 过滤」每日记录：开了的显示真实净盈亏，被拦下的显示推算净盈亏 ──
const btcLogColumns = [
  { title: '日期', dataIndex: 'day', key: 'day', width: 64, render: v => <span className="num">{v}</span> },
  { title: 'BTC 24h', dataIndex: 'btc_pct', key: 'btc_pct', width: 84, align: 'right',
    render: v => v == null ? <span className="muted">没取到</span> : <PnlCell value={v} suffix="%" /> },
  { title: '门槛', dataIndex: 'threshold', key: 'threshold', width: 72, align: 'right',
    render: v => <span className="num muted">{v}%</span> },
  { title: '结果', key: 'result', width: 150,
    render: (_, r) => r.blocked ? <Chip tone="orange">没开</Chip>
      : r.btc_pct != null && r.btc_pct <= r.threshold ? <span><Chip tone="green">放行</Chip> <span className="muted">开关关着，本会拦</span></span>
      : <Chip tone="green">放行</Chip> },
  { title: '净盈亏', dataIndex: 'pnl', key: 'pnl', width: 150, align: 'right',
    render: (v, r) => v == null ? <span className="muted">{r.blocked ? '等收盘后推算' : '—'}</span>
      : <span><PnlCell value={v} /> <span className="muted">{r.blocked ? `推算·${r.est_reason}` : '真实'}</span></span> },
  { title: '手续费', dataIndex: 'fee', key: 'fee', width: 78, align: 'right', render: v => <PnlCell value={v} /> },
  { title: '资金费', dataIndex: 'funding', key: 'funding', width: 78, align: 'right', render: v => <PnlCell value={v} /> },
]

function BtcLogBlock({ rows, batches, loading }) {
  const pick = b => ({ pnl: b?.net_pnl, fee: b?.commission, funding: b?.funding })
  const real = new Map(batches.filter(b => b.all_closed).map(b => [b.open_time_key, b]))
  const data = rows.map(r => ({
    ...r, key: r.open_anchor, day: r.open_anchor.slice(5, 10),
    ...(r.blocked
      ? { pnl: r.est_pnl, fee: r.est_fee, funding: r.est_funding }
      : pick(real.get(r.open_anchor.slice(0, 16)))),
  }))
  const blocked = data.filter(r => r.blocked)
  const est = blocked.reduce((a, r) => a + (r.est_pnl || 0), 0)

  return (
    <Panel flush title="BTC 过滤记录" subtitle={`${data.length} 天`}
      extra={<span className="kv-inline">没开 {blocked.length} 天，推算合计 <PnlCell value={est} /></span>}>
      <div className="sub-head"><span>推算 = 按模拟盘币价和当时的止盈止损算“如果开了”，已扣手续费（实盘平均费率）和资金费（币安真实费率）</span></div>
      <Table columns={btcLogColumns} dataSource={data} loading={loading} size="small" scroll={{ x: 'max-content' }}
        pagination={{ pageSize: 10, size: 'small' }} locale={{ emptyText: '从下一次 00:30 开始记录' }} />
    </Panel>
  )
}

// ── 按周期分组表 ──
function BatchBlock({ batches, netPnl, loading, extra }) {
  return (
    <Panel
      flush
      title="周期记录"
      subtitle={`${batches.length} 周期`}
      extra={
        <>
          <span className="kv-inline">累计净 <PnlCell value={netPnl} /></span>
          {extra}
        </>
      }
    >
      <Spin spinning={loading}>
        <div className="sub-head"><Chip tone="cyan">跌幅榜-空</Chip><span>无过滤 · 净 = 毛 + 手续费 + 资金费</span></div>
        <Table
          columns={batchColumns}
          dataSource={batches}
          pagination={{ pageSize: 10, showSizeChanger: true, pageSizeOptions: [10, 20, 30, 50], size: 'small' }}
          scroll={{ x: 'max-content' }}
          size="small"
          rowClassName={r => (r.net_pnl > 0 ? 'row-profit' : r.net_pnl < 0 ? 'row-loss' : '')}
          locale={{ emptyText: '暂无记录' }}
        />
      </Spin>
    </Panel>
  )
}

export default function Dashboard() {
  const [rt, setRt] = useState(null)        // 主账号 8h
  const [rt24, setRt24] = useState(null)     // 子账号 24h
  const [logs, setLogs] = useState([])       // 8h open_log
  const [logs24, setLogs24] = useState([])   // 24h open_log
  const [loadingRt, setLoadingRt] = useState(false)
  const [loadingLog, setLoadingLog] = useState(true)
  const [updatedRt, setUpdatedRt] = useState(null)
  const [timeFilter, setTimeFilter] = useState('all') // 8h 按时段筛选
  // 开关：real_* 自动开单（默认开）；stoploss_* 组内止损（默认关）。真值以 /api/switches 为准
  const [switches, setSwitches] = useState({ real_8h: true, real_24h: true, stoploss_8h: false, stoploss_24h: false, presettle_24h: false, btcfilter_24h: false })
  const [sizeMult, setSizeMult] = useState(null) // 24h 仓位倍数 {next, current, min, max, ...}
  const [btcLog, setBtcLog] = useState([]) // 24h「BTC 过滤」每日记录
  const [switchesLoaded, setSwitchesLoaded] = useState(false) // 首次成功拉到 /api/switches 前，开关灰掉，不把挂载默认值当真相展示
  // 8h 实盘暂停使用（2026-12-24）：默认隐藏，点按钮可展开；选择记在本机浏览器
  const [show8h, setShow8h] = useState(() => localStorage.getItem('dashboard.show8h') === '1')
  const toggle8h = () => setShow8h(v => { localStorage.setItem('dashboard.show8h', v ? '0' : '1'); return !v })

  const fetchAll = async () => {
    setLoadingRt(true)
    setLoadingLog(true)
    // 各请求独立结算：任一接口失败（如 /api/realtime 因币安抖动返回 500）不影响其余；
    // 开关状态尤其必须独立刷新——它是“止损/自动开单是否已武装”的唯一显示依据
    const [r1, r2, r3, r4, r5, r6, r7] = await Promise.allSettled([
      axios.get('/api/realtime'),
      axios.get('/api/open_log_8h'),
      axios.get('/api/realtime_24h'),
      axios.get('/api/open_log_24h'),
      axios.get('/api/switches'),
      axios.get('/api/size_mult_24h'),
      axios.get('/api/btc_filter_log_24h'),
    ])
    const ok = r => r.status === 'fulfilled' && r.value?.data && !r.value.data.error
    if (ok(r1)) setRt(r1.value.data)
    if (r2.status === 'fulfilled') setLogs(r2.value.data || [])
    if (r3.status === 'fulfilled') setRt24(r3.value.data || null)
    if (r4.status === 'fulfilled') setLogs24(r4.value.data || [])
    if (ok(r5)) { setSwitches(s => ({ ...s, ...r5.value.data })); setSwitchesLoaded(true) } // 合并而非整体替换，避免覆盖刚点的乐观状态
    setSizeMult(ok(r6) ? r6.value.data : null)
    if (ok(r7)) setBtcLog(r7.value.data)
    setUpdatedRt(new Date().toLocaleTimeString())
    setLoadingRt(false)
    setLoadingLog(false)
  }
  useEffect(() => { fetchAll() }, [])

  // 切换开关（乐观更新，失败回滚）。kind: 'open' 自动开单 | 'sl' 组内止损 | 'ps' 结算前平 | 'btc' BTC 过滤
  const toggleSwitch = async (key, val, kind = 'open') => {
    setSwitches(s => ({ ...s, [key]: val }))
    try {
      await axios.post('/api/switch', { key, enabled: val })
      if (kind === 'sl') {
        if (val) message.warning('已开启组内止损：合计浮亏触及阈值时自动整组市价平仓（约 30 秒内生效）')
        else message.info('已关闭组内止损')
      } else if (kind === 'ps') {
        if (val) message.warning('已开启结算前平：0/8/16 点结算前 5 分钟，预测费率 ≤ −0.30% 的币单独市价平（不看盈亏）')
        else message.info('已关闭结算前平')
      } else if (kind === 'btc') {
        if (val) message.warning('已开启 BTC 过滤：00:30 开仓时 BTC 24h 涨跌 ≤ −0.75% 就不开新仓（已有持仓照常）')
        else message.info('已关闭 BTC 过滤')
      } else {
        if (val) message.success('已开启自动开单：下个周期恢复开仓')
        else message.info('已关闭自动开单：下个周期不再开新仓（已有持仓的监控/平仓照常）')
      }
    } catch (e) {
      setSwitches(s => ({ ...s, [key]: !val }))
      message.error('切换失败，请重试')
    }
  }

  // 8h：按周期分组 + 时段筛选
  const allLoserBatches8 = useMemo(() => groupBatches(logs, '跌幅榜-空（无过滤）'), [logs])
  const timeOptions = useMemo(() => {
    const set = new Set()
    for (const b of allLoserBatches8) set.add(b.open_time_key.slice(11, 16))
    return [...set].sort()
  }, [allLoserBatches8])
  const matchTime = b => timeFilter === 'all' || b.open_time_key.slice(11, 16) === timeFilter
  const loserBatches8 = allLoserBatches8.filter(matchTime)
  const net8 = loserBatches8.reduce((a, b) => a + b.net_pnl, 0)

  // 24h：单窗口 00:30，无需时段筛选
  const loserBatches24 = useMemo(() => groupBatches(logs24, '跌幅榜-空（无过滤）'), [logs24])
  const net24 = loserBatches24.reduce((a, b) => a + b.net_pnl, 0)

  // 24h 说明与止损标签显示的是“正在生效”的线：有持仓按持仓组的倍数，没持仓按下一组的
  const active24 = sizeMult ? (sizeMult.current || sizeMult.next) : null

  const switchProps = { switches, switchesLoaded, toggleSwitch }
  // 隐藏 8h 时仍拉它的实时持仓：万一还有仓（残留/手动开），在顶部提示，避免藏起来没人看
  const open8h = (rt?.positions || []).length

  // 24h 各块：两种布局共用，只写一处
  const head24 = (
    <AccountHeader tag="子账号2" tagTone="purple" name="24h 实盘" rt={rt24}
      note={`组内 ${active24 ? `+${active24.tp}U` : '止盈线'} 提前平，否则 23:56 前定时平（00:00 结算前清仓${active24 ? `，${sizeMult.current ? '当前持仓' : '下一组'} ${active24.mult}x 仓位` : ''}）`}
      switchKey="real_24h" slKey="stoploss_24h" slLabel={active24 ? `止损 −${active24.sl}U` : '止损'}
      psKey="presettle_24h" psLabel="结算前平 ≤−0.30%"
      btcKey="btcfilter_24h" btcLabel="BTC ≤−0.75% 不开"
      extraChip={<SizeMultChip info={sizeMult} balance={rt24?.balance} onSaved={fetchAll} />}
      extraStat={
        <Stat icon={<LineChartOutlined />} label="累计净" unit="U" tone={loadingLog && !loserBatches24.length ? 'flat' : pnlTone(net24)}
          value={loserBatches24.length ? fmtSigned(net24) : '—'}
          hint={`${loserBatches24.length} 组 · 已扣手续费和资金费`} />
      }
      {...switchProps} />
  )
  const positions24 = <PositionsBlock rt={rt24} strategyKey="real_24h" accountLabel="子账号2 · 24h" />
  const btcLog24 = <BtcLogBlock rows={btcLog} batches={loserBatches24} loading={loadingLog} />

  return (
    <div>
      <PageHeader
        title="实盘看板"
        subtitle={show8h ? '子账号1 · 8h  /  子账号2 · 24h · 跌幅榜-空（无过滤）' : '子账号2 · 24h · 跌幅榜-空（无过滤）'}
        extra={
          <>
            <Button onClick={toggle8h}>{show8h ? '隐藏 8h 实盘' : '显示 8h 实盘'}</Button>
            <span className="page-meta">{updatedRt ? `更新于 ${updatedRt}` : '未刷新'}</span>
            <Button type="primary" icon={<ReloadOutlined />}
              loading={loadingRt || loadingLog} onClick={fetchAll}>
              刷新全部
            </Button>
          </>
        }
      />

      {!show8h && open8h > 0 && (
        <div className="notice-warn">
          8h 实盘已隐藏，但子账号1 还有 {open8h} 笔持仓。
          <Button size="small" type="link" onClick={toggle8h}>展开查看</Button>
        </div>
      )}

      {show8h ? (
        /* ── 8h（子账号1）与 24h（子账号2）左右并排；窄屏自动上下堆叠 ── */
        <Row gutter={[16, 16]}>
          <Col xs={24} lg={12}>
            <div className="panel-stack">
              <AccountHeader tag="子账号1" tagTone="blue" name="8h 实盘" rt={rt}
                note="组内 +10U 提前平，否则 :56 前定时平（结算前清仓）"
                switchKey="real_8h" slKey="stoploss_8h" slLabel="止损 −20U" {...switchProps} />
              <PositionsBlock rt={rt} strategyKey="real_8h" accountLabel="子账号1 · 8h" />
              <BatchBlock batches={loserBatches8} netPnl={net8} loading={loadingLog}
                extra={
                  <Select size="small" style={{ minWidth: 120 }} value={timeFilter} onChange={setTimeFilter}
                    options={[{ label: '全部时段', value: 'all' }, ...timeOptions.map(t => ({ label: `${t} 周期`, value: t }))]} />
                } />
            </div>
          </Col>
          <Col xs={24} lg={12}>
            <div className="panel-stack">
              {head24}
              {positions24}
              {btcLog24}
            </div>
          </Col>
        </Row>
      ) : (
        /* ── 只看 24h：头卡占满一行；中间左边持仓、右边 BTC 过滤记录；24h 周期记录不单列（BTC 过滤记录已含每天净盈亏），累计净放在账户卡里 ── */
        <div className="panel-stack">
          {head24}
          <Row gutter={[16, 16]}>
            <Col xs={24} xl={12}>{positions24}</Col>
            <Col xs={24} xl={12}>{btcLog24}</Col>
          </Row>
        </div>
      )}
    </div>
  )
}
