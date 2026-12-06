# 上传 GitHub

本目录已经排除了本机密钥、数据库、模型、会话日志和 IDE 缓存。公开仓库推荐名称 `ecommerce-agent`。

## GitHub 网页方式

1. 登录 GitHub，新建名为 `ecommerce-agent` 的 **Public** 仓库。
2. 不要让 GitHub 自动生成 README、`.gitignore` 或许可证，仓库已有前两项；许可证按自己的授权意愿另行决定。
3. 解压项目包，在仓库选择 **Add file → Upload files**，上传项目目录内的源码文件和子目录；不要上传 ZIP 本身，也不要上传包外的本机原项目目录。
4. 保持 `README.md`、`compose.yaml`、`Dockerfile` 位于仓库根目录，避免多套一层项目目录。确认 `.gitignore` 和 `.env.example` 也已上传。
5. 查看待提交文件清单，确认没有 `.env`、`data/`、`models/`、`reports/` 或个人简历，提交。

上传后 GitHub 应直接显示项目 README。招聘者通过 README 查看能力、运行步骤和评估边界；他人的电脑运行时仍要准备原始数据、模型与自己的密钥。

## 已安装 Git 的方式

在项目目录初始化并提交，已有 Git 仓库时跳过初始化：

```powershell
git init -b main
git add .
git status --short
git commit -m "Initial release of ecommerce analysis agent"
```

若 Git 提示未配置身份，填写自己希望用于 GitHub 提交的名称和邮箱后重试。不要填写 API Key 作为 Git 身份或凭据。

创建空的公开仓库后，使用 GitHub 页面显示的**自己的仓库 HTTPS 地址**：

```powershell
git remote add origin https://github.com/YOUR_USERNAME/ecommerce-agent.git
git push -u origin main
```

`YOUR_USERNAME` 必须替换；按 Git 的账户登录流程授权，不把访问令牌发到聊天里。第一次上传后，将真实仓库地址加入简历。
