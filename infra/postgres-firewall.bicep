// 子模板接收主模板传入的服务器名称和出口 IP 数组。
param serverName string
param outboundIpAddresses array

// existing 只引用已有服务器，不会在这里再创建一台。
// 主模板负责服务器创建和部署依赖，本模块负责其子资源。
resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' existing = {
  name: serverName
}

// 每个可能出口 IP 一条规则，不开放全部 Azure 服务或整个互联网。
// for 为数组中每个地址生成一条资源声明，Azure 再部署这些防火墙规则。
// address 是当前 IP，index 是从 0 开始的下标，用于生成不重复的规则名。
// 同一服务器的管理操作可能互斥，逐条写入以避免 ServerIsBusy。
@batchSize(1)
resource rules 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2024-08-01' = [for (address, index) in outboundIpAddresses: {
  // 防火墙规则是数据库服务器的子资源。
  parent: postgres
  name: 'app-outbound-${index}'
  properties: {
    // 起止地址相同，表示只允许这一个 IP，而不是一整段地址。
    startIpAddress: address
    endIpAddress: address
  }
}]

// 出口 IP 可能被多个应用共享，放行 IP 不能代替数据库的身份认证。
// 更换计划或重建网站后应核对规则；增量部署不会自动删除过时的旧规则。
