import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  createBrowserRouter,
  NavLink,
  Navigate,
  Outlet,
  RouterProvider,
  useLocation,
} from "react-router-dom";
import {
  BookOpen,
  ChevronRight,
  CircleHelp,
  FolderOpen,
  LayoutDashboard,
  Layers3,
  ListChecks,
  LogOut,
  Menu,
  Settings2,
  ShieldCheck,
  Tag,
  Upload,
  ArrowUpRight,
  X,
} from "lucide-react";
import { useSession } from "./lib/session";
import { errorMessage } from "./lib/api";
import { Notice, Spinner } from "./components/ui";
import OverviewPage from "./pages/OverviewPage";
import AssetsPage from "./pages/AssetsPage";
import UploadPage from "./pages/UploadPage";
import TasksPage from "./pages/TasksPage";
import TagsPage from "./pages/TagsPage";
import SettingsPage from "./pages/SettingsPage";
import AuthorizationsPage from "./pages/AuthorizationsPage";
import GuidePage from "./pages/GuidePage";

const navigation = [
  { path: "overview", label: "工作概览", icon: LayoutDashboard },
  { path: "assets", label: "素材库", icon: FolderOpen },
  { path: "upload", label: "上传中心", icon: Upload },
  { path: "tasks", label: "处理任务", icon: ListChecks },
  { path: "tags", label: "标签管理", icon: Tag, admin: true },
  { path: "settings", label: "模型与配置", icon: Settings2, admin: true },
  { path: "authorizations", label: "声音授权", icon: ShieldCheck, admin: true },
  { path: "guide", label: "API 调用指南", icon: BookOpen },
];
function Login() {
  const { login } = useSession();
  const [value, setValue] = useState(""),
    [pending, setPending] = useState(false),
    [error, setError] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      await login(value);
      setValue("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setPending(false);
    }
  }
  return (
    <div className="login-layout">
      <section className="login-story">
        <div className="brand">
          <span className="brand-symbol">
            <Layers3 size={24} />
          </span>
          <span>
            多模态素材库<small>ASSET WORKSPACE</small>
          </span>
        </div>
        <div>
          <span className="eyebrow">ONE WORKSPACE. EVERY FORMAT.</span>
          <h1>
            让素材有序，
            <br />
            让内容可被找到。
          </h1>
          <p>
            将文本、图片、视频与声音汇聚一处。
            <br />
            从上传、理解到语义检索，管理每一步处理。
          </p>
          <div className="login-formats">
            <span>图片</span>
            <span>视频</span>
            <span>音频</span>
            <span>文本</span>
          </div>
        </div>
        <small>模型推理通过 API 连接 · 数据由你的服务管理</small>
      </section>
      <main className="login-main">
        <form className="login-card" onSubmit={submit}>
          <span className="eyebrow">连接工作空间</span>
          <h2>欢迎回来</h2>
          <p className="muted">
            使用后端签发的 API Key 登录，系统将识别对应项目与权限。
          </p>
          <label className="field">
            API Key
            <input
              name="api-key"
              type="password"
              autoComplete="current-password"
              required
              value={value}
              onChange={(event) => setValue(event.target.value)}
              placeholder="粘贴你的项目 API Key"
            />
          </label>
          {error && <Notice tone="error">{error}</Notice>}
          <button
            className="button primary login-submit"
            disabled={pending || !value.trim()}
          >
            {pending ? "正在验证连接" : "连接工作空间"}
            <ArrowUpRight size={18} />
          </button>
          <p className="login-note">
            <ShieldCheck size={16} />
            凭据仅保留在当前浏览器会话，退出后清除。
          </p>
          <details className="login-help">
            <summary>如何获取 API Key？</summary>
            <p>
              使用后端初始化命令创建项目凭据。开发环境请先启动 8000
              端口的后端服务，前端通过同源代理访问。生产环境访问后端的
              /console/。
            </p>
          </details>
        </form>
      </main>
    </div>
  );
}
function Layout() {
  const { identity, logout } = useSession(),
    [open, setOpen] = useState(false);
  const [uploadPending, setUploadPending] = useState(false);
  useEffect(() => {
    const handler = (event: Event) =>
      setUploadPending(Boolean((event as CustomEvent<boolean>).detail));
    window.addEventListener("console:upload-pending", handler);
    return () => window.removeEventListener("console:upload-pending", handler);
  }, []);
  function exitSession() {
    if (
      !uploadPending ||
      window.confirm(
        "上传队列仍有未提交或未确认的文件。退出将清空队列并中止传输，部分文件可能已经入队。确认退出？",
      )
    )
      logout();
  }
  const location = useLocation();
  const current = navigation.find((item) =>
    location.pathname.endsWith("/" + item.path),
  );
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        跳到主要内容
      </a>
      {open && (
        <button
          className="nav-scrim"
          aria-label="关闭导航"
          onClick={() => setOpen(false)}
        />
      )}
      <aside className={`sidebar ${open ? "is-open" : ""}`}>
        <div className="brand">
          <span className="brand-symbol">
            <Layers3 size={23} />
          </span>
          <span>
            多模态素材库<small>ASSET WORKSPACE</small>
          </span>
          <button
            className="icon-button mobile-close"
            aria-label="关闭导航"
            onClick={() => setOpen(false)}
          >
            <X size={20} />
          </button>
        </div>
        <div className="workspace-card">
          <span className="workspace-avatar">
            {identity?.project_name?.slice(0, 1) || "P"}
          </span>
          <div>
            <strong>{identity?.project_name}</strong>
            <small>{identity?.tenant_name}</small>
          </div>
          <span className="workspace-indicator" />
        </div>
        <div className="nav-section-label">工作空间</div>
        <nav aria-label="主要导航">
          {navigation
            .filter((item) => !item.admin || identity?.is_admin)
            .map((item, index) => (
              <NavLink
                key={item.path}
                to={item.path}
                onClick={() => setOpen(false)}
                className={({ isActive }) =>
                  `${isActive ? "active" : ""} ${index === 4 ? "nav-separated" : ""}`
                }
              >
                <item.icon size={19} aria-hidden="true" />
                <span>{item.label}</span>
                <ChevronRight className="nav-arrow" size={15} />
              </NavLink>
            ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-tip">
            <CircleHelp size={20} />
            <strong>从上传一份素材开始</strong>
            <p>
              API 完成内容理解，
              <br />
              管理端跟踪处理进度。
            </p>
            <NavLink to="guide" onClick={() => setOpen(false)}>
              查看接入指南 <ArrowUpRight size={15} />
            </NavLink>
          </div>
          <div className="sidebar-user">
            <span className="user-avatar">
              {identity?.is_admin ? "A" : "U"}
            </span>
            <div>
              <strong>
                {identity?.is_admin ? "项目管理员" : "项目调用方"}
              </strong>
              <small>当前会话已连接</small>
            </div>
            <button
              className="icon-button"
              title="退出登录"
              aria-label="退出登录"
              onClick={exitSession}
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <div className="workspace-main">
        <header className="topbar">
          <div className="breadcrumb">
            <button
              className="icon-button mobile-menu"
              aria-label="打开导航"
              aria-expanded={open}
              onClick={() => setOpen(true)}
            >
              <Menu size={21} />
            </button>
            <span>工作空间</span>
            <ChevronRight size={14} />
            <strong>{current?.label || "管理工作台"}</strong>
          </div>
          <div className="topbar-right">
            <span className="connection">
              <span />
              API 已认证
            </span>
            <span className="role-label">
              {identity?.is_admin ? "管理员" : "调用方"}
            </span>
          </div>
        </header>
        <main id="main-content" className="page-content">
          <Outlet />
        </main>
        <footer className="workspace-footer">
          <span>多模态素材管理工作台</span>
          <span>API 驱动 · 当前项目范围内数据</span>
        </footer>
      </div>
    </div>
  );
}
function Admin({ children }: { children: React.ReactNode }) {
  const { identity } = useSession();
  return identity?.is_admin ? children : <Navigate to="/assets" replace />;
}
const router = createBrowserRouter(
  [
    {
      path: "/",
      element: <Layout />,
      children: [
        { index: true, element: <Navigate to="assets" replace /> },
        { path: "overview", element: <OverviewPage /> },
        { path: "assets", element: <AssetsPage /> },
        { path: "upload", element: <UploadPage /> },
        { path: "tasks", element: <TasksPage /> },
        {
          path: "tags",
          element: (
            <Admin>
              <TagsPage />
            </Admin>
          ),
        },
        {
          path: "settings",
          element: (
            <Admin>
              <SettingsPage />
            </Admin>
          ),
        },
        {
          path: "authorizations",
          element: (
            <Admin>
              <AuthorizationsPage />
            </Admin>
          ),
        },
        { path: "guide", element: <GuidePage /> },
        { path: "*", element: <Navigate to="/assets" replace /> },
      ],
    },
  ],
  { basename: "/console" },
);
export function App() {
  const { identity, loading } = useSession();
  if (loading)
    return (
      <div className="app-loading">
        <Spinner label="正在验证工作空间" />
      </div>
    );
  if (!identity) return <Login />;
  return <RouterProvider router={router} />;
}
