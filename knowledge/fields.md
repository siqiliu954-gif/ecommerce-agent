# 数据字段说明
文档编号：FIELDS-001
版本：1.0

## 数据来源与范围
来源：UCI Online Retail。
原始数据是交易明细，一行不等于一笔订单。
时间范围：2010-12-01 至 2011-12-09。
金额单位：英镑。

## sales 视图字段
- source_row：原始 Excel 行号，可追溯交易明细。
- invoice_no：订单号，同一订单可能有多行商品明细。
- stock_code：商品编号。
- description：商品描述，可能缺失。
- quantity：该行交易的商品数量。
- invoice_date：交易时间。
- unit_price：商品单价，单位为英镑。
- customer_id：客户编号，可能缺失。
- country：客户所属国家，存储为英文。
- sales_amount：该行数量乘以单价。
- is_duplicate：完全重复明细标记，1 表示首次出现之后的重复记录。

## 国家名称
英国对应 United Kingdom。
荷兰对应 Netherlands。
法国对应 France。
德国对应 Germany。
EIRE 是数据中的爱尔兰标签。