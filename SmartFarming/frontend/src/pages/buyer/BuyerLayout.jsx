import React, { useState, useEffect, useRef } from 'react';
import { useNavigate, useLocation, Link } from 'react-router-dom';
import { useAuthStore } from '../../store/authStore';
import { API_BASE_URL } from '../../services/api';
import '../../styles/buyer.css';

const NAV_SECTIONS = [
  {
    title: 'Main',
    items: [
      { key: 'dashboard', path: '/buyer/dashboard', icon: '📊', label: 'Dashboard' },
    ],
  },
  {
    title: 'Shopping',
    items: [
      { key: 'marketplace', path: '/buyer/marketplace', icon: '🛒', label: 'Marketplace' },
      { key: 'cart', path: '/buyer/cart', icon: '🧺', label: 'My Cart' },
      { key: 'checkout', path: '/buyer/checkout', icon: '💳', label: 'Checkout' },
    ],
  },
  {
    title: 'Communication',
    items: [
      { key: 'chat', path: '/buyer/chat', icon: '💬', label: 'Chat with Farmers' },
      { key: 'alerts', path: '/buyer/alerts', icon: '🔔', label: 'Price-Drop Alerts' },
    ],
  },
  {
    title: 'Smart Features',
    items: [
      { key: 'early-access', path: '/buyer/early-access', icon: '🚀', label: 'Early Product Access' },
      { key: 'recommendations', path: '/buyer/recommendations', icon: '✨', label: 'Recommendations' },
      { key: 'ai-assistant', path: '/farmer/agribot', icon: '🤖', label: 'AI Shopping Assistant' },
      { key: 'deals', path: '/buyer/deals', icon: '🎁', label: 'Exclusive Deals' },
    ],
  },
  {
    title: 'VIP Premium',
    items: [
      { key: 'vip', path: '/buyer/vip', icon: '👑', label: 'VIP Offers' },
      { key: 'first-access', path: '/buyer/vip#first-access', icon: '⚡', label: 'First Access' },
      { key: 'priority', path: '/buyer/vip#priority', icon: '🛡️', label: 'Top Priority Support' },
      { key: 'future-ai', path: '/buyer/vip#future-ai', icon: '🔮', label: 'Future AI Features' },
    ],
  },
  {
    title: 'Orders',
    items: [
      { key: 'orders', path: '/buyer/orders', icon: '📋', label: 'My Orders' },
    ],
  },
  {
    title: 'Account',
    items: [
      { key: 'profile', path: '/buyer/profile', icon: '👤', label: 'My Profile' },
      { key: 'settings', path: '/buyer/settings', icon: '⚙️', label: 'Settings' },
    ],
  },
];

export default function BuyerLayout({ children }) {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, logout } = useAuthStore();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [notifPanelOpen, setNotifPanelOpen] = useState(false);
  const [notifications, setNotifications] = useState([]);
  const profileRef = useRef(null);
  const notifRef = useRef(null);
  const markingReadRef = useRef(false);

  const formatTimeAgo = (ts) => {
    try {
      const diff = Math.floor((Date.now() - new Date(ts).getTime()) / 60000);
      if (isNaN(diff) || diff < 1) return 'Just now';
      if (diff < 60) return `${diff} min ago`;
      if (diff < 1440) return `${Math.floor(diff / 60)}h ago`;
      return `${Math.floor(diff / 1440)}d ago`;
    } catch { return 'Just now'; }
  };

  const getNotifIcon = (type) => {
    const map = { order: '📦', delivery: '✅', promo: '🎉', message: '💬', alert: '⚠️', admin: '📢' };
    return map[type] || '🔔';
  };

  const persistLocalRead = (localId = null) => {
    try {
      const stored = JSON.parse(localStorage.getItem('sf_notifications_buyers') || '[]');
      const updated = stored.map(n =>
        localId === null || `local_${n.id}` === localId ? { ...n, read: true } : n
      );
      localStorage.setItem('sf_notifications_buyers', JSON.stringify(updated));
    } catch {}
  };

  // Load real notifications from PostgreSQL backend + localStorage fallback
  const loadBuyerNotifs = async () => {
    if (markingReadRef.current) return;
    let dbNotifs = [];
    try {
      const token = localStorage.getItem('access_token');
      if (token) {
        const res = await fetch(`${API_BASE_URL}/auth/notifications`, {
          headers: { Authorization: `Bearer ${token}` }
        });
        const data = await res.json();
        const list = data?.success
          ? (data.notifications || [])
          : (Array.isArray(data) ? data : []);
        dbNotifs = list.map(n => ({
          id: n.id,
          type: n.type || 'admin',
          icon: getNotifIcon(n.type || 'admin'),
          title: n.title || (n.type === 'admin' ? 'Admin Announcement' : 'Notification'),
          text: n.message,
          time: formatTimeAgo(n.created_at || n.timestamp),
          unread: !n.is_read,
          isAdmin: (n.type || 'admin') === 'admin',
          isDb: true,
        }));
      }
    } catch (err) {
      console.error('Error loading buyer notifications from API:', err);
    }

    // Load localStorage admin broadcasts (deduplicated against DB rows)
    let localNotifs = [];
    try {
      const dbMessages = new Set(dbNotifs.map(n => (n.text || '').trim().toLowerCase()));
      const stored = JSON.parse(localStorage.getItem('sf_notifications_buyers') || '[]');
      localNotifs = stored
        .filter(n => !n.dismissed && !dbMessages.has((n.message || '').trim().toLowerCase()))
        .map(n => ({
          id: `local_${n.id}`,
          type: 'admin',
          icon: '📢',
          title: 'Admin Announcement',
          text: n.message,
          time: formatTimeAgo(n.timestamp),
          unread: !n.read,
          isAdmin: true,
          isDb: false,
        }));
    } catch {}

    if (markingReadRef.current) return;
    setNotifications([...dbNotifs, ...localNotifs]);
  };

  useEffect(() => {
    const handleClick = (e) => {
      if (profileRef.current && !profileRef.current.contains(e.target)) setProfileMenuOpen(false);
      if (notifRef.current && !notifRef.current.contains(e.target)) setNotifPanelOpen(false);
    };
    document.addEventListener('mousedown', handleClick);

    loadBuyerNotifs();
    const pollInterval = setInterval(loadBuyerNotifs, 10000);
    const handleStorage = (e) => { if (e.key === 'sf_notifications_buyers') loadBuyerNotifs(); };
    const handleFocus = () => loadBuyerNotifs();
    const handleVis = () => { if (document.visibilityState === 'visible') loadBuyerNotifs(); };
    window.addEventListener('storage', handleStorage);
    window.addEventListener('focus', handleFocus);
    document.addEventListener('visibilitychange', handleVis);

    return () => {
      clearInterval(pollInterval);
      document.removeEventListener('mousedown', handleClick);
      window.removeEventListener('storage', handleStorage);
      window.removeEventListener('focus', handleFocus);
      document.removeEventListener('visibilitychange', handleVis);
    };
  }, []);

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  const handleNav = (path) => {
    navigate(path);
    setSidebarOpen(false);
    setProfileMenuOpen(false);
  };

  const isActive = (path) => location.pathname === path || location.pathname.startsWith(path + '/');

  const displayName = user?.name || user?.first_name || 'Buyer';
  const nameParts = displayName.split(' ');
  const userInitials = `${(nameParts[0] || 'B')[0]}${(nameParts[1] || '')[0] || ''}`.toUpperCase();
  const unreadCount = notifications.filter(n => n.unread).length;

  const markAllRead = async () => {
    markingReadRef.current = true;
    setNotifications(prev => prev.map(n => ({ ...n, unread: false })));
    persistLocalRead(null);
    try {
      const token = localStorage.getItem('access_token');
      if (!token) return;
      await fetch(`${API_BASE_URL}/auth/notifications/read-all`, {
        method: 'POST',
        keepalive: true,
        headers: { Authorization: `Bearer ${token}` }
      });
    } catch (err) {
      console.error('Error marking buyer notifications read:', err);
    } finally {
      markingReadRef.current = false;
    }
  };

  const profileMenuItems = [
    { icon: '👤', label: 'My Profile', path: '/buyer/profile' },
    { icon: '⚙️', label: 'Settings', path: '/buyer/settings' },
    { icon: '🛒', label: 'Marketplace', path: '/buyer/marketplace' },
    { icon: '📋', label: 'My Orders', path: '/buyer/orders' },
    { icon: '🧺', label: 'My Cart', path: '/buyer/cart' },
  ];

  return (
    <div className="buyer-layout">
      {/* Mobile overlay */}
      <div
        className={`buyer-sidebar-overlay ${sidebarOpen ? 'show' : ''}`}
        onClick={() => setSidebarOpen(false)}
      />

      {/* Sidebar */}
      <aside className={`buyer-sidebar ${sidebarOpen ? 'open' : ''}`}>
        <div className="buyer-sidebar-brand">
          <div className="brand-icon">🛍️</div>
          <div>
            <h2>SmartFarmer</h2>
            <span>Buyer Dashboard</span>
          </div>
        </div>

        <div className="buyer-sidebar-user">
          <div className="user-avatar">{userInitials}</div>
          <div className="user-info">
            <div className="user-name">{displayName}</div>
            <div className="user-role">Verified Buyer</div>
          </div>
        </div>

        <nav className="buyer-nav">
          {NAV_SECTIONS.map((section) => (
            <div key={section.title} className="buyer-nav-section">
              <div className="buyer-nav-section-title">{section.title}</div>
              {section.items.map((item) => (
                <Link
                  key={item.key}
                  to={item.path}
                  className={`buyer-nav-item ${isActive(item.path) ? 'active' : ''}`}
                  onClick={() => setSidebarOpen(false)}
                  style={{ textDecoration: 'none', color: 'inherit', WebkitTapHighlightColor: 'rgba(59,130,246,0.2)', touchAction: 'manipulation' }}
                >
                  <span className="nav-icon">{item.icon}</span>
                  {item.label}
                </Link>
              ))}
            </div>
          ))}
        </nav>

        <div className="buyer-sidebar-footer">
          <button className="buyer-logout-btn" onClick={handleLogout}>
            <span className="nav-icon">🚪</span>
            Logout
          </button>
        </div>
      </aside>

      {/* Main content */}
      <main className="buyer-main">
        <div className="buyer-topbar">
          <div className="buyer-topbar-left">
            <button className="buyer-menu-toggle" onClick={() => setSidebarOpen(!sidebarOpen)}>
              ☰
            </button>
            <div>
              <h1>SmartFarmer</h1>
            </div>
          </div>

          <div className="buyer-topbar-right">
            {/* Cart Quick Button */}
            <button
              className="buyer-topbar-btn"
              onClick={() => navigate('/buyer/cart')}
              title="Cart"
            >
              🧺
            </button>

            {/* Notifications Bell */}
            <div ref={notifRef} style={{ position: 'relative' }}>
              <button
                className="buyer-topbar-btn"
                onClick={() => {
                  const nextOpen = !notifPanelOpen;
                  setNotifPanelOpen(nextOpen);
                  setProfileMenuOpen(false);
                  if (nextOpen && unreadCount > 0) {
                    markAllRead();
                  }
                }}
                title="Notifications"
              >
                🔔
                {unreadCount > 0 && (
                  <span className="badge-count">{unreadCount}</span>
                )}
              </button>

              {notifPanelOpen && (
                <div className="buyer-notif-panel">
                  <div className="buyer-notif-panel-header">
                    <h3>🔔 Notifications</h3>
                    <button onClick={markAllRead}>Mark all read</button>
                  </div>
                  <div className="buyer-notif-list">
                    {notifications.length > 0 ? notifications.map(n => (
                      <div
                        key={n.id}
                        className={`buyer-notif-item ${n.unread ? 'unread' : ''}`}
                        onClick={async () => {
                          setNotifications(prev => prev.map(x => x.id === n.id ? { ...x, unread: false } : x));
                          if (typeof n.id === 'number') {
                            try {
                              const token = localStorage.getItem('access_token');
                              if (token) {
                                await fetch(`${API_BASE_URL}/auth/notifications/${n.id}/read`, {
                                  method: 'POST',
                                  keepalive: true,
                                  headers: { Authorization: `Bearer ${token}` }
                                });
                              }
                            } catch (e) {
                              console.error('Error marking single buyer notification read:', e);
                            }
                          } else if (typeof n.id === 'string' && n.id.startsWith('local_')) {
                            persistLocalRead(n.id);
                          }
                          if (n.type === 'order' || n.type === 'delivery') navigate('/buyer/orders');
                          setNotifPanelOpen(false);
                        }}
                      >
                        <div className={`notif-icon ${n.type}`}>{n.icon}</div>
                        <div className="notif-content">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                            <p className="notif-title">{n.title}</p>
                            {n.isAdmin && <span style={{ fontSize: '0.5rem', fontWeight: 700, padding: '1px 5px', borderRadius: 4, background: '#fef3c7', color: '#d97706', border: '1px solid #fde68a', whiteSpace: 'nowrap' }}>ADMIN</span>}
                          </div>
                          <p className="notif-text">{n.text}</p>
                          <span className="notif-time">{n.time}</span>
                        </div>
                      </div>
                    )) : (
                      <div className="buyer-notif-empty">
                        <div className="empty-bell">🔔</div>
                        <p>No notifications yet</p>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Profile Dropdown */}
            <div ref={profileRef} style={{ position: 'relative' }}>
              <button
                className={`buyer-profile-trigger ${profileMenuOpen ? 'open' : ''}`}
                onClick={() => { setProfileMenuOpen(!profileMenuOpen); setNotifPanelOpen(false); }}
              >
                <div className="profile-avatar">{userInitials}</div>
                <div className="profile-info">
                  <span className="profile-name">{displayName}</span>
                  <span className="profile-role">Buyer</span>
                </div>
                <span className="profile-chevron">▼</span>
              </button>

              {profileMenuOpen && (
                <div className="buyer-dropdown">
                  <div className="buyer-dropdown-header">
                    <h4>{displayName}</h4>
                    <p>{user?.email || user?.phone || 'Verified Buyer'}</p>
                  </div>

                  {profileMenuItems.map(item => (
                    <button
                      key={item.path}
                      className="buyer-dropdown-item"
                      onClick={() => handleNav(item.path)}
                    >
                      <span className="item-icon">{item.icon}</span>
                      {item.label}
                    </button>
                  ))}

                  <div className="buyer-dropdown-divider" />

                  <button className="buyer-dropdown-item danger" onClick={handleLogout}>
                    <span className="item-icon">🚪</span>
                    Logout
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="buyer-content">
          {children}
        </div>
      </main>
    </div>
  );
}
