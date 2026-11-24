"use client";

import { useState, useEffect, useCallback, Suspense } from 'react';
import CreditsPage from '@/components/Mithril/CreditsPage';
import DatabaseUsagePage from '@/components/Mithril/DatabaseUsagePage';
import JobHealthPanel from '@/components/Mithril/JobHealthPanel';
import ProductionTemplateEditor from '@/components/Mithril/ProductionTemplateEditor';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/shadcnUI/Card';
import { Button } from '@/components/shadcnUI/Button';
import { Badge } from '@/components/shadcnUI/Badge';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/shadcnUI/Table';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/shadcnUI/Dialog';
import { Input } from '@/components/shadcnUI/Input';
import { Label } from '@/components/shadcnUI/Label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/shadcnUI/Select';
import {
  UserPlus,
  Edit,
  Trash2,
  Key,
  Shield,
  User as UserIcon,
  CreditCard,
  Database,
  LayoutTemplate,
  ClipboardCheck,
  ListChecks,
} from 'lucide-react';
import { AdminAuthGate } from '@/components/Mithril/auth';
import { useMithrilAuth } from '@/components/Mithril/auth';
import MithrilHeader from '@/components/Mithril/MithrilHeader';
import { useToast } from '@/hooks/use-toast';
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogAction,
  AlertDialogCancel,
} from '@/components/shadcnUI/AlertDialog';
import type { MithrilUserRole, MithrilApprovalStatus, UserCredits } from '@/components/Mithril/services/firestore/types';
import { subscribeToAllBalances } from '@/components/Mithril/services/firestore/credits';
import { GrantCreditsDialog } from '@/components/Mithril/shared/GrantCreditsDialog';
import { formatSpend, remainingUsd } from '@/lib/credits/format';
import QaReviewQueue from '@/components/Mithril/QaReview/QaReviewQueue';
import QaDiagnosticsSection from '@/components/Mithril/QaReview/QaDiagnosticsSection';
import ContinuityRulesPanel from '@/components/Mithril/Admin/ContinuityRulesPanel';
import { useLanguage } from '@/contexts/LanguageContext';
import { useRc3Config } from '@/lib/rc3/useRc3Config';

interface AdminUser {
  id: string;
  email: string;
  role: MithrilUserRole;
  displayName: string;
  isActive: boolean;
  approvalStatus: MithrilApprovalStatus;
  createdAt: string | null;
  lastLoginAt: string | null;
}

function formatDate(isoString: string | null): string {
  if (!isoString) return 'Never';
  return new Date(isoString).toLocaleDateString();
}

type AdminTab = 'users' | 'credits' | 'database' | 'templates' | 'qa-review' | 'continuity-rules';

export default function AdminPage() {
  return (
    <AdminAuthGate>
      <AdminContent />
    </AdminAuthGate>
  );
}

function AdminContent() {
  const [activeTab, setActiveTab] = useState<AdminTab>('users');
  const { t } = useLanguage();
  // RC4 E4c (U-E4c-6): the continuity rules only matter where the v4 path is on; the tab is hidden elsewhere.
  const showContinuityRules = useRc3Config()?.stateReview?.enabled === true;

  return (
    <div className="min-h-screen bg-[#f0f4f9] dark:bg-[#111]">
      <MithrilHeader />
      <div className="px-12 pt-20 pb-2">
        <div className="flex gap-1 border-b border-gray-200 dark:border-gray-800 mb-6">
          <Button
            variant="ghost"
            onClick={() => setActiveTab('users')}
            className={`h-auto gap-2 rounded-none px-4 py-2.5 text-sm font-medium border-b-2 hover:bg-transparent transition-colors -mb-px ${
              activeTab === 'users'
                ? 'border-[#619CD1] text-[#619CD1]'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            <Shield className="w-4 h-4" />
            User Management
          </Button>
          <Button
            variant="ghost"
            onClick={() => setActiveTab('credits')}
            className={`h-auto gap-2 rounded-none px-4 py-2.5 text-sm font-medium border-b-2 hover:bg-transparent transition-colors -mb-px ${
              activeTab === 'credits'
                ? 'border-[#619CD1] text-[#619CD1]'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            <CreditCard className="w-4 h-4" />
            Credits
          </Button>
          <Button
            variant="ghost"
            onClick={() => setActiveTab('database')}
            className={`h-auto gap-2 rounded-none px-4 py-2.5 text-sm font-medium border-b-2 hover:bg-transparent transition-colors -mb-px ${
              activeTab === 'database'
                ? 'border-[#619CD1] text-[#619CD1]'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            <Database className="w-4 h-4" />
            Usage
          </Button>
          <Button
            variant="ghost"
            onClick={() => setActiveTab('templates')}
            className={`h-auto gap-2 rounded-none px-4 py-2.5 text-sm font-medium border-b-2 hover:bg-transparent transition-colors -mb-px ${
              activeTab === 'templates'
                ? 'border-[#619CD1] text-[#619CD1]'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            <LayoutTemplate className="w-4 h-4" />
            Templates
          </Button>
          <Button
            variant="ghost"
            onClick={() => setActiveTab('qa-review')}
            className={`h-auto gap-2 rounded-none px-4 py-2.5 text-sm font-medium border-b-2 hover:bg-transparent transition-colors -mb-px ${
              activeTab === 'qa-review'
                ? 'border-[#619CD1] text-[#619CD1]'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
            }`}
          >
            <ClipboardCheck className="w-4 h-4" />
            QA Review
          </Button>
          {showContinuityRules && (
            <Button
              variant="ghost"
              onClick={() => setActiveTab('continuity-rules')}
              className={`h-auto gap-2 rounded-none px-4 py-2.5 text-sm font-medium border-b-2 hover:bg-transparent transition-colors -mb-px ${
                activeTab === 'continuity-rules'
                  ? 'border-[#619CD1] text-[#619CD1]'
                  : 'border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300'
              }`}
            >
              <ListChecks className="w-4 h-4" />
              {t('rc3_continuity_rules_tab')}
            </Button>
          )}
        </div>
      </div>
      {activeTab === 'users' ? (
        <div className="px-12 pb-8">
          <UserManagementContent />
        </div>
      ) : activeTab === 'credits' ? (
        <Suspense fallback={<div className="p-8 text-gray-400">Loading...</div>}>
          <CreditsPage hideHeader adminMode />
        </Suspense>
      ) : activeTab === 'templates' ? (
        <ProductionTemplateEditor />
      ) : activeTab === 'qa-review' ? (
        <div className="px-12 pb-8 space-y-6">
          <QaReviewQueue />
          <QaDiagnosticsSection />
        </div>
      ) : activeTab === 'continuity-rules' ? (
        <div className="px-4 pb-8 sm:px-12">
          <ContinuityRulesPanel />
        </div>
      ) : (
        <>
          <div className="px-12">
            <JobHealthPanel />
          </div>
          <Suspense fallback={<div className="p-8 text-gray-400">Loading...</div>}>
            <DatabaseUsagePage />
          </Suspense>
        </>
      )}
    </div>
  );
}

function UserManagementContent() {
  const { user: currentUser } = useMithrilAuth();
  const { toast } = useToast();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Delete confirmation — replaces the native confirm() popup, mirroring
  // ProjectListPage's AlertDialog treatment of project deletion.
  const [deleteTarget, setDeleteTarget] = useState<AdminUser | null>(null);

  // Create user state
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [createForm, setCreateForm] = useState({
    email: '',
    password: '',
    displayName: '',
    role: 'user' as MithrilUserRole,
  });
  const [createLoading, setCreateLoading] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Edit user state
  const [isEditOpen, setIsEditOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<AdminUser | null>(null);
  const [editForm, setEditForm] = useState({
    displayName: '',
    role: 'user' as MithrilUserRole,
  });
  const [editLoading, setEditLoading] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  // Credit balances (live from Firestore) and the grant dialog (#1053 S11)
  const [balances, setBalances] = useState<Record<string, UserCredits>>({});
  const [grantTarget, setGrantTarget] = useState<AdminUser | null>(null);

  // Reset password state
  const [isResetOpen, setIsResetOpen] = useState(false);
  const [resetUser, setResetUser] = useState<AdminUser | null>(null);
  const [newPassword, setNewPassword] = useState('');
  const [resetLoading, setResetLoading] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);

  const loadUsers = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await fetch('/api/mithril/admin/users');
      const data = await response.json();

      if (response.ok) {
        setUsers(data.users);
      } else {
        setError(data.error || 'Failed to load users');
      }
    } catch {
      setError('Failed to load users');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadUsers();
  }, [loadUsers]);

  useEffect(() => subscribeToAllBalances(setBalances), []);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setCreateError(null);

    try {
      setCreateLoading(true);
      const response = await fetch('/api/mithril/admin/users/create', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(createForm),
      });

      const data = await response.json();

      if (response.ok) {
        setIsCreateOpen(false);
        setCreateForm({ email: '', password: '', displayName: '', role: 'user' });
        await loadUsers();
      } else {
        setCreateError(data.error || 'Failed to create user');
      }
    } catch {
      setCreateError('An error occurred');
    } finally {
      setCreateLoading(false);
    }
  }

  async function handleEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editingUser) return;
    setEditError(null);

    try {
      setEditLoading(true);
      const response = await fetch(`/api/mithril/admin/users/${editingUser.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(editForm),
      });

      const data = await response.json();

      if (response.ok) {
        setIsEditOpen(false);
        setEditingUser(null);
        await loadUsers();
      } else {
        setEditError(data.error || 'Failed to update user');
      }
    } catch {
      setEditError('An error occurred');
    } finally {
      setEditLoading(false);
    }
  }

  async function handleResetPassword(e: React.FormEvent) {
    e.preventDefault();
    if (!resetUser) return;
    setResetError(null);

    try {
      setResetLoading(true);
      const response = await fetch(`/api/mithril/admin/users/${resetUser.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: newPassword }),
      });

      const data = await response.json();

      if (response.ok) {
        setIsResetOpen(false);
        setResetUser(null);
        setNewPassword('');
      } else {
        setResetError(data.error || 'Failed to reset password');
      }
    } catch {
      setResetError('An error occurred');
    } finally {
      setResetLoading(false);
    }
  }

  async function handleToggleActive(user: AdminUser) {
    const activating = !user.isActive;
    const body: Record<string, unknown> = { isActive: activating };
    if (activating && user.approvalStatus === 'pending') {
      body.approvalStatus = 'approved';
    }

    try {
      const response = await fetch(`/api/mithril/admin/users/${user.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });

      const data = await response.json();

      if (response.ok) {
        await loadUsers();
      } else {
        toast({ variant: 'destructive', title: 'Failed to update user', description: data.error });
      }
    } catch {
      toast({ variant: 'destructive', title: 'An error occurred' });
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    const user = deleteTarget;
    setDeleteTarget(null);

    try {
      const response = await fetch(`/api/mithril/admin/users/${user.id}`, {
        method: 'DELETE',
      });

      const data = await response.json();

      if (response.ok) {
        await loadUsers();
        toast({ variant: 'success', title: 'User deleted' });
      } else {
        toast({ variant: 'destructive', title: 'Failed to delete user', description: data.error });
      }
    } catch {
      toast({ variant: 'destructive', title: 'An error occurred' });
    }
  }

  function openEdit(user: AdminUser) {
    setEditingUser(user);
    setEditForm({ displayName: user.displayName, role: user.role });
    setEditError(null);
    setIsEditOpen(true);
  }

  function openReset(user: AdminUser) {
    setResetUser(user);
    setNewPassword('');
    setResetError(null);
    setIsResetOpen(true);
  }

  const isSelf = (userId: string) => currentUser?.id === userId;

  return (
    <>
        <Card className="dark:bg-[#211F21] dark:border-gray-800">
          <CardHeader>
            <div className="flex justify-between items-center">
              <div>
                <CardTitle className="text-2xl flex items-center gap-2">
                  <Shield className="w-6 h-6 text-[#619CD1]" />
                  User Management
                </CardTitle>
                <CardDescription>
                  Manage Mithril user accounts
                </CardDescription>
              </div>
              <Button
                onClick={() => {
                  setCreateForm({ email: '', password: '', displayName: '', role: 'user' });
                  setCreateError(null);
                  setIsCreateOpen(true);
                }}
                className="bg-[#619CD1] hover:bg-[#4A84BA]"
              >
                <UserPlus className="w-4 h-4 mr-2" />
                Create User
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            {error && (
              <div className="mb-4 p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
                {error}
              </div>
            )}

            {loading ? (
              <div className="flex justify-center py-8">
                <div className="w-8 h-8 border-4 border-[#619CD1] border-t-transparent rounded-full animate-spin" />
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Display Name</TableHead>
                    <TableHead>Email</TableHead>
                    <TableHead>Role</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Balance</TableHead>
                    <TableHead>Last Login</TableHead>
                    <TableHead>Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {users.map((user) => (
                    <TableRow key={user.id}>
                      <TableCell className="font-medium">
                        {user.displayName}
                        {isSelf(user.id) && (
                          <span className="ml-2 text-xs text-gray-400">(you)</span>
                        )}
                      </TableCell>
                      <TableCell>{user.email}</TableCell>
                      <TableCell>
                        <Badge
                          variant={user.role === 'admin' ? 'default' : 'secondary'}
                          className={
                            user.role === 'admin' ? 'bg-[#619CD1]' : ''
                          }
                        >
                          {user.role === 'admin' ? (
                            <>
                              <Shield className="w-3 h-3 mr-1" /> Admin
                            </>
                          ) : (
                            <>
                              <UserIcon className="w-3 h-3 mr-1" /> User
                            </>
                          )}
                        </Badge>
                      </TableCell>
                      <TableCell>
                        {user.isActive ? (
                          <Badge variant="default" className="bg-green-600">Active</Badge>
                        ) : user.approvalStatus === 'pending' ? (
                          <Badge variant="outline" className="border-yellow-500 text-yellow-500">Pending Approval</Badge>
                        ) : user.approvalStatus === 'rejected' ? (
                          <Badge variant="destructive">Rejected</Badge>
                        ) : (
                          <Badge variant="destructive">Inactive</Badge>
                        )}
                      </TableCell>
                      <TableCell className="font-mono text-sm">
                        {(() => {
                          const remaining = remainingUsd(balances[user.id]);
                          return remaining === null ? '—' : formatSpend(remaining, null);
                        })()}
                      </TableCell>
                      <TableCell className="text-gray-500">
                        {formatDate(user.lastLoginAt)}
                      </TableCell>
                      <TableCell>
                        <div className="flex gap-1 flex-wrap">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => openEdit(user)}
                          >
                            <Edit className="w-3 h-3 mr-1" />
                            Edit
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => openReset(user)}
                          >
                            <Key className="w-3 h-3 mr-1" />
                            Password
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setGrantTarget(user)}
                          >
                            Grant
                          </Button>
                          {!isSelf(user.id) && (
                            <>
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => handleToggleActive(user)}
                                className={!user.isActive && user.approvalStatus === 'pending' ? 'border-yellow-500 text-yellow-600 hover:bg-yellow-50 dark:hover:bg-yellow-900/20' : ''}
                              >
                                {user.isActive ? 'Deactivate' : user.approvalStatus === 'pending' ? 'Approve' : 'Activate'}
                              </Button>
                              <Button
                                variant="destructive"
                                size="sm"
                                onClick={() => setDeleteTarget(user)}
                              >
                                <Trash2 className="w-3 h-3 mr-1" />
                                Delete
                              </Button>
                            </>
                          )}
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                  {users.length === 0 && (
                    <TableRow>
                      <TableCell colSpan={7} className="text-center py-8 text-gray-500">
                        No users found
                      </TableCell>
                    </TableRow>
                  )}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

      {/* Create User Dialog */}
      <Dialog open={isCreateOpen} onOpenChange={setIsCreateOpen}>
        <DialogContent className="dark:bg-[#211F21]">
          <form onSubmit={handleCreate}>
            <DialogHeader>
              <DialogTitle>Create New User</DialogTitle>
              <DialogDescription>Add a new user account</DialogDescription>
            </DialogHeader>
            <div className="grid gap-4 py-4">
              {createError && (
                <div className="p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
                  {createError}
                </div>
              )}
              <div className="grid gap-2">
                <Label htmlFor="create-email">Email</Label>
                <Input
                  id="create-email"
                  type="email"
                  value={createForm.email}
                  onChange={(e) =>
                    setCreateForm({ ...createForm, email: e.target.value })
                  }
                  required
                />
              </div>
              <div className="grid gap-2">
                <Label htmlFor="create-name">Display Name</Label>
                <Input
                  id="create-name"
                  value={createForm.displayName}
                  onChange={(e) =>
                    setCreateForm({ ...createForm, displayName: e.target.value })
                  }
                  required
                />
              </div>
              <div className="grid gap-2">
                <Label htmlFor="create-password">Password</Label>
                <Input
                  id="create-password"
                  type="password"
                  value={createForm.password}
                  onChange={(e) =>
                    setCreateForm({ ...createForm, password: e.target.value })
                  }
                  minLength={8}
                  required
                />
                <p className="text-xs text-gray-500">Minimum 8 characters</p>
              </div>
              <div className="grid gap-2">
                <Label htmlFor="create-role">Role</Label>
                <Select
                  value={createForm.role}
                  onValueChange={(value: MithrilUserRole) =>
                    setCreateForm({ ...createForm, role: value })
                  }
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="z-[9999]">
                    <SelectItem value="user">User</SelectItem>
                    <SelectItem value="admin">Admin</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setIsCreateOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={createLoading}
                className="bg-[#619CD1] hover:bg-[#4A84BA]"
              >
                {createLoading ? 'Creating...' : 'Create User'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Edit User Dialog */}
      <Dialog open={isEditOpen} onOpenChange={setIsEditOpen}>
        <DialogContent className="dark:bg-[#211F21]">
          <form onSubmit={handleEdit}>
            <DialogHeader>
              <DialogTitle>Edit User</DialogTitle>
              <DialogDescription>
                Update {editingUser?.displayName}
              </DialogDescription>
            </DialogHeader>
            <div className="grid gap-4 py-4">
              {editError && (
                <div className="p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
                  {editError}
                </div>
              )}
              <div className="grid gap-2">
                <Label htmlFor="edit-name">Display Name</Label>
                <Input
                  id="edit-name"
                  value={editForm.displayName}
                  onChange={(e) =>
                    setEditForm({ ...editForm, displayName: e.target.value })
                  }
                  required
                />
              </div>
              <div className="grid gap-2">
                <Label htmlFor="edit-role">Role</Label>
                <Select
                  value={editForm.role}
                  onValueChange={(value: MithrilUserRole) =>
                    setEditForm({ ...editForm, role: value })
                  }
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="z-[9999]">
                    <SelectItem value="user">User</SelectItem>
                    <SelectItem value="admin">Admin</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setIsEditOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={editLoading}
                className="bg-[#619CD1] hover:bg-[#4A84BA]"
              >
                {editLoading ? 'Saving...' : 'Save Changes'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Grant credits dialog (#1053 S11) */}
      <GrantCreditsDialog
        open={grantTarget !== null}
        onOpenChange={(open) => { if (!open) setGrantTarget(null); }}
        target={grantTarget ? { id: grantTarget.id, displayName: grantTarget.displayName } : null}
        credits={grantTarget ? balances[grantTarget.id] ?? null : null}
      />

      {/* Reset Password Dialog */}
      <Dialog open={isResetOpen} onOpenChange={setIsResetOpen}>
        <DialogContent className="dark:bg-[#211F21]">
          <form onSubmit={handleResetPassword}>
            <DialogHeader>
              <DialogTitle>Reset Password</DialogTitle>
              <DialogDescription>
                Set a new password for {resetUser?.displayName}
              </DialogDescription>
            </DialogHeader>
            <div className="grid gap-4 py-4">
              {resetError && (
                <div className="p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
                  {resetError}
                </div>
              )}
              <div className="grid gap-2">
                <Label htmlFor="reset-password">New Password</Label>
                <Input
                  id="reset-password"
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  minLength={8}
                  required
                />
                <p className="text-xs text-gray-500">Minimum 8 characters</p>
              </div>
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setIsResetOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={resetLoading}
                className="bg-[#619CD1] hover:bg-[#4A84BA]"
              >
                {resetLoading ? 'Resetting...' : 'Reset Password'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete confirmation — replaces the native confirm() popup. */}
      <AlertDialog open={!!deleteTarget} onOpenChange={(open) => { if (!open) setDeleteTarget(null); }}>
        <AlertDialogContent className="dark:bg-[#211F21]">
          <AlertDialogHeader>
            <AlertDialogTitle>
              {`Are you sure you want to delete "${deleteTarget?.displayName}"?`}
            </AlertDialogTitle>
            <AlertDialogDescription>
              This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleConfirmDelete}
              className="bg-red-600 hover:bg-red-700 text-white"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
