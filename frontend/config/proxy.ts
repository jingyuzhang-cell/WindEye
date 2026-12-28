/**
 * @name 代理的配置
 * @see 在生产环境 代理是无法生效的，所以这里没有生产环境的配置
 * -------------------------------
 * The agent cannot take effect in the production environment
 * so there is no configuration of the production environment
 * For details, please see
 * https://pro.ant.design/docs/deploy
 *
 * @doc https://umijs.org/docs/guides/proxy
 */
const apiTarget = process.env.WINDEYE_API_TARGET || 'http://127.0.0.1:8002';

export default {
  dev: {
    '/api/': {
      target: apiTarget,
      changeOrigin: true,
      // SSE streaming: ensure proxy doesn't buffer event streams.
      // http-proxy-middleware pipes response by default, but some
      // configurations may buffer.  We keep it minimal — no response
      // interceptors that could trigger buffering.
      headers: {
        Connection: 'keep-alive',
      },
    },
    '/health': {
      target: apiTarget,
      changeOrigin: true,
    },
  },
  /**
   * @name 详细的代理配置
   * @doc https://github.com/chimurai/http-proxy-middleware
   */
  test: {
    // localhost:8000/api/** -> https://preview.pro.ant.design/api/**
    '/api/': {
      target: 'https://proapi.azurewebsites.net',
      changeOrigin: true,
      pathRewrite: { '^': '' },
    },
  },
  pre: {
    '/api/': {
      target: 'your pre url',
      changeOrigin: true,
      pathRewrite: { '^': '' },
    },
  },
};
