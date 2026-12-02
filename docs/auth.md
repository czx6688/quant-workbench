# 本地账户与 Web 登录

首次使用 `admin` 和初始密码 `123456` 可直接进入工作台。用户名只接受英文字母和数字。登录后可在账户栏自愿修改密码。新密码可使用可打印的标点符号，无固定最短或最长长度，须含非空白字符并避开控制字符。

登录密码采用独立随机盐与 scrypt 单向哈希存入 SQLite。登录验证只比较派生值。AES 需要保留能还原密码的解密密钥，因此由带盐哈希承担登录密码验证。 [OWASP 密码存储指引](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) · [NIST 单因素密码要求](https://pages.nist.gov/800-63-4/sp800-63b.html)

登录 Cookie 仅由本机浏览器发送给 API，采用 HttpOnly 和 SameSite=Strict，12 小时到期。SQLite 保存不可直接用来登录的会话摘要。退出撤销当前会话，改密撤销该账户所有会话并为当前浏览器发放新会话。连续输错五次后暂停认证 60 秒。业务写操作同时要求受信本机 Origin 和临时写令牌。

工作台服务监听回环地址。日常入口为一键启动器打开的本机页面。健康检查可匿名访问，已登录的会话可访问 `/api/v1/openapi.json` 查看接口契约。
