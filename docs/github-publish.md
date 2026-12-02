# GitHub 发布步骤

从通过隐私检查的源码包开始。在空目录解压源码包，并在该目录建立首次提交。工作台的登录和模拟接口在本机运行，GitHub 仓库用于托管源码。

## 发布前确认

- 在 `backend` 运行 `uv run --locked pytest`，在 `frontend` 运行 `npm.cmd test` 和 `npm.cmd run build`。新机器先安装依赖。 [开发说明](development.md)
- 分别记录真实端点连通性、真实账户认证和本地替身验收。具备授权时，用覆盖多个交易日的小批次验证 Tushare 日线导入，用券商页面刷新模拟账户、持仓和订单列表。缺少凭据或已登录的 OpenD 时，真实账户认证保留为待验。密钥只填本机工作台，富途登录在官方 OpenD 完成。 [接口接入说明](external-interfaces.md)
- 核对提交清单中的源码、文档、测试、资产、依赖锁文件及许可证。排除个人行情、财务数据、账户信息、`.env`、数据库、运行日志、缓存、依赖目录和构建产物。`.env.example` 使用空值或占位值。
- 核对项目 MIT 许可证和随源码分发的第三方声明。[项目许可证](../LICENSE) · [第三方声明](../THIRD_PARTY_NOTICES.md)
- 在 GitHub 新建空仓库，选择可见性。使用源码包自带的 README、`.gitignore` 和许可证。[GitHub 导入说明](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github?platform=windows)

## 暂存与检查

在解压后的源码根目录打开 PowerShell。使用你希望公开显示的作者名和 GitHub 账户设置提供的隐私邮箱。[GitHub 隐私邮箱](https://docs.github.com/en/account-and-profile/reference/email-addresses-reference#your-noreply-email-address)

```powershell
git init -b main
git config --local user.name "PUBLIC_NAME"
git config --local user.email "GITHUB_NOREPLY_EMAIL"
git add -- .
git -c core.whitespace=cr-at-eol,-blank-at-eof diff --cached --check
git diff --cached --name-only
git status --short
```

检查暂存内容和准备公开的提交元数据。发现私有文件时，将相应路径从暂存区移除并更新 `.gitignore`。如密钥曾进入历史，应先撤销或轮换密钥，再核查历史及远端。[GitHub 敏感数据移除说明](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository)

## 提交与推送

把 `OWNER/REPOSITORY` 换成 GitHub 网页显示的仓库路径。身份验证使用 Git 的浏览器登录或系统凭据管理器。

```powershell
git commit -m "Initial release of Quant Workbench"
git remote add origin https://github.com/OWNER/REPOSITORY.git
git remote get-url origin
git push -u origin main
```

推送后查看 GitHub 首页是否显示 `README.md`，确认 `readme_agent.md` 可打开，再到 Actions 核对后端和前端检查结果。
