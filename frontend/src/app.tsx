import { LinkOutlined } from '@ant-design/icons';
import type { Settings as LayoutSettings } from '@ant-design/pro-components';
import { SettingDrawer } from '@ant-design/pro-components';
import type { RequestConfig, RunTimeLayoutConfig } from '@umijs/max';
import { history, Link, useLocation } from '@umijs/max';
import { App } from 'antd';
import React from 'react';
import KeepAlive, { AliveScope } from 'react-activation';
import {
  AvatarDropdown,
  AvatarName,
  Footer,
  Question,
  SelectLang,
} from '@/components';
import { currentUser as queryCurrentUser } from '@/services/ant-design-pro/api';
import defaultSettings from '../config/defaultSettings';
import { devAuthUser, isDevAuthBypassEnabled } from './auth/devAuthBypass';
import { installAuthFetch } from './auth/installAuthFetch';
import { errorConfig } from './requestErrorConfig';
import { setStaticMessage } from '@/utils/staticMessage';
import '@ant-design/v5-patch-for-react-19';

const isDev = process.env.NODE_ENV === 'development';
const isDevOrTest = isDev || process.env.CI;
const loginPath = '/user/login';

installAuthFetch();

const chunkReloadKey = 'windeye:chunk-reload';

if (typeof window !== 'undefined') {
  window.addEventListener('unhandledrejection', (event) => {
    const reason = event.reason;
    const message = String(reason?.message || reason || '');
    const isChunkLoadError = reason?.name === 'ChunkLoadError'
      || /Loading chunk .* failed|ChunkLoadError/i.test(message);

    if (!isChunkLoadError || sessionStorage.getItem(chunkReloadKey) === window.location.pathname) {
      return;
    }

    event.preventDefault();
    sessionStorage.setItem(chunkReloadKey, window.location.pathname);
    window.location.reload();
  });

  window.addEventListener('load', () => {
    window.setTimeout(() => sessionStorage.removeItem(chunkReloadKey), 5000);
  });
}

/**
 * @see https://umijs.org/docs/api/runtime-config#getinitialstate
 * */
export async function getInitialState(): Promise<{
  settings?: Partial<LayoutSettings>;
  currentUser?: API.CurrentUser;
  loading?: boolean;
  fetchUserInfo?: () => Promise<API.CurrentUser | undefined>;
}> {
  const fetchUserInfo = async () => {
    if (isDevAuthBypassEnabled) {
      return devAuthUser;
    }

    try {
      const msg = await queryCurrentUser({
        skipErrorHandler: true,
      });
      return msg.data;
    } catch (_error) {
      history.push(loginPath);
    }
    return undefined;
  };
  // 如果不是登录页面，执行
  const { location } = history;
  if (isDevAuthBypassEnabled) {
    if ([loginPath, '/user/register', '/user/register-result'].includes(location.pathname)) {
      const redirect = new URLSearchParams(location.search).get('redirect');
      history.replace(redirect?.startsWith('/') ? redirect : '/welcome');
    }

    return {
      fetchUserInfo,
      currentUser: devAuthUser,
      settings: defaultSettings as Partial<LayoutSettings>,
    };
  }

  if (
    ![loginPath, '/user/register', '/user/register-result'].includes(
      location.pathname,
    )
  ) {
    const currentUser = await fetchUserInfo();
    return {
      fetchUserInfo,
      currentUser,
      settings: defaultSettings as Partial<LayoutSettings>,
    };
  }
  return {
    fetchUserInfo,
    settings: defaultSettings as Partial<LayoutSettings>,
  };
}

// ProLayout 支持的api https://procomponents.ant.design/components/layout

function StaticMessageBridge() {
  const { message } = App.useApp();
  React.useEffect(() => {
    setStaticMessage(message);
  }, [message]);
  return null;
}

function RoutePageCache({ children }: React.PropsWithChildren) {
  const { pathname } = useLocation();

  if (pathname === loginPath) {
    return children;
  }

  return (
    <KeepAlive
      cacheKey={pathname}
      name={pathname}
      autoFreeze
      saveScrollPosition="screen"
    >
      {children}
    </KeepAlive>
  );
}

export const layout: RunTimeLayoutConfig = ({
  initialState,
  setInitialState,
}) => {
  return {
    actionsRender: () => [
      <Question key="doc" />,
      <SelectLang key="SelectLang" />,
    ],
    avatarProps: {
      src: initialState?.currentUser?.avatar,
      title: <AvatarName />,
      render: (_, avatarChildren) => (
        <AvatarDropdown>{avatarChildren}</AvatarDropdown>
      ),
    },
    waterMarkProps: {
      content: initialState?.currentUser?.name,
    },
    footerRender: () => false,
    onPageChange: () => {
      const { location } = history;
      if (isDevAuthBypassEnabled) {
        if (location.pathname === loginPath) {
          history.replace('/welcome');
        }
        return;
      }

      // 如果没有登录，重定向到 login
      if (!initialState?.currentUser && location.pathname !== loginPath) {
        history.push(loginPath);
      }
    },
    bgLayoutImgList: [
      {
        src: 'https://mdn.alipayobjects.com/yuyan_qk0oxh/afts/img/D2LWSqNny4sAAAAAAAAAAAAAFl94AQBr',
        left: 85,
        bottom: 100,
        height: '303px',
      },
      {
        src: 'https://mdn.alipayobjects.com/yuyan_qk0oxh/afts/img/C2TWRpJpiC0AAAAAAAAAAAAAFl94AQBr',
        bottom: -68,
        right: -45,
        height: '303px',
      },
      {
        src: 'https://mdn.alipayobjects.com/yuyan_qk0oxh/afts/img/F6vSTbj8KpYAAAAAAAAAAAAAFl94AQBr',
        bottom: 0,
        left: 0,
        width: '331px',
      },
    ],
    links: isDevOrTest
      ? [
          <Link key="openapi" to="/umi/plugin/openapi" target="_blank">
            <LinkOutlined />
            <span>OpenAPI 文档</span>
          </Link>,
        ]
      : [],
    menuHeaderRender: undefined,
    // 自定义 403 页面
    // unAccessible: <div>unAccessible</div>,
    // 增加一个 loading 的状态
    childrenRender: (children) => {
      // if (initialState?.loading) return <PageLoading />;
      return (
        <App>
          <StaticMessageBridge />
          <AliveScope>
            <RoutePageCache>{children}</RoutePageCache>
          </AliveScope>
          {isDevOrTest && (
            <SettingDrawer
              disableUrlParams
              enableDarkTheme
              settings={initialState?.settings}
              onSettingChange={(settings) => {
                setInitialState((preInitialState) => ({
                  ...preInitialState,
                  settings,
                }));
              }}
            />
          )}
        </App>
      );
    },
    ...initialState?.settings,
  };
};

/**
 * @name request 配置，可以配置错误处理
 * 它基于 axios 和 ahooks 的 useRequest 提供了一套统一的网络请求和错误处理方案。
 * @doc https://umijs.org/docs/max/request#配置
 */
export const request: RequestConfig = {
  baseURL: '/',
  ...errorConfig,
};
