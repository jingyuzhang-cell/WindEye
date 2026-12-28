/**
 * @see https://umijs.org/docs/max/access#access
 * */
export default function access(
  initialState: { currentUser?: API.CurrentUser } | undefined,
) {
  const { currentUser } = initialState ?? {};
  // 管理员和普通用户均拥有全部功能权限
  const hasFullAccess = currentUser?.access === 'admin' || currentUser?.access === 'user';
  return {
    canAdmin: Boolean(currentUser && hasFullAccess),
    canViewSystem: hasFullAccess,
    canManageUsers: hasFullAccess,
    canManageRoles: hasFullAccess,
    canViewAuditLogs: hasFullAccess,
    canViewApiLogs: hasFullAccess,
  };
}
