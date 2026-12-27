import { Bell, Shield, Key, TrendingUp, Gem, Clock, Sparkles } from 'lucide-react';

export const NOTIFICATION_ICONS: Record<string, typeof Bell> = {
  pro_activated: Sparkles,
  pro_extended: Sparkles,
  pro_expiring: Clock,
  pro_adjusted: Sparkles,
  pro_revoked: Sparkles,
  admin_granted: Shield,
  admin_revoked: Shield,
  secret_granted: Key,
  secret_revoked: Key,
  stock_granted: TrendingUp,
  stock_revoked: TrendingUp,
  gem_granted: Gem,
  gem_revoked: Gem,
  stock_trader_type_new: TrendingUp,
  stock_delisted: TrendingUp,
  stock_relisted: TrendingUp,
};

export { Bell as DefaultNotificationIcon };
