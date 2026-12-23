/**
 * Optional Firebase Web SDK Auth + Realtime Database listener integration.
 * Uses only public Firebase client config exposed by /api/config/public.
 * Cleans up all listeners properly when switching accounts or signing out.
 */

let firebaseApp = null;
let fbAuth = null;
let fbDb = null;
let fbModules = null;
let activeUnsubscribers = [];

export async function initFirebaseClient(firebaseConfig) {
  if (!firebaseConfig || !firebaseConfig.enabled) {
    return false;
  }
  try {
    const [appMod, authMod, dbMod] = await Promise.all([
      import("https://www.gstatic.com/firebasejs/10.14.1/firebase-app.js"),
      import("https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js"),
      import("https://www.gstatic.com/firebasejs/10.14.1/firebase-database.js"),
    ]);
    firebaseApp = appMod.initializeApp(firebaseConfig);
    fbAuth = authMod.getAuth(firebaseApp);
    fbDb = dbMod.getDatabase(firebaseApp);
    fbModules = { appMod, authMod, dbMod };
    return true;
  } catch (err) {
    console.warn("Firebase Web SDK failed to load; falling back to REST polling.", err);
    return false;
  }
}

export function isFirebaseAuthReady() {
  return Boolean(fbAuth && fbModules);
}

export function onFirebaseAuthChange(cb) {
  if (!fbAuth || !fbModules) return () => {};
  return fbModules.authMod.onAuthStateChanged(fbAuth, cb);
}

export async function firebaseSignIn(email, password) {
  const cred = await fbModules.authMod.signInWithEmailAndPassword(fbAuth, email, password);
  return cred.user.getIdToken();
}

export async function firebaseSignUp(email, password) {
  const cred = await fbModules.authMod.createUserWithEmailAndPassword(fbAuth, email, password);
  return cred.user.getIdToken();
}

export async function firebaseGetIdToken() {
  if (!fbAuth || !fbAuth.currentUser) return "";
  return fbAuth.currentUser.getIdToken();
}

export async function firebaseSignOut() {
  cleanupRealtimeListeners();
  if (fbAuth && fbModules) {
    await fbModules.authMod.signOut(fbAuth);
  }
}

export function cleanupRealtimeListeners() {
  for (const unsub of activeUnsubscribers) {
    try {
      if (typeof unsub === "function") unsub();
    } catch {
      // ignore cleanup errors
    }
  }
  activeUnsubscribers = [];
}

/**
 * Subscribe to retailer-isolated RTDB paths so the UI updates automatically
 * when new orders, messages, products, inventory, customers, or social connections change.
 */
export function subscribeRetailerRealtime(retailerId, callbacks) {
  cleanupRealtimeListeners();
  if (!fbDb || !fbModules || !retailerId) return false;
  const { ref, onValue } = fbModules.dbMod;

  const watch = (path, handler) => {
    if (!handler) return;
    const r = ref(fbDb, path);
    const unsub = onValue(
      r,
      (snap) => handler(snap.val()),
      (err) => console.warn(`RTDB listener error (${path}):`, err.message)
    );
    activeUnsubscribers.push(unsub);
  };

  watch(`retail_platform/orders/${retailerId}`, callbacks.onOrders);
  watch(`retail_platform/conversations/${retailerId}`, callbacks.onConversations);
  watch(`retail_platform/retailers/${retailerId}/products`, callbacks.onProducts);
  watch(`retail_platform/retailers/${retailerId}/inventory`, callbacks.onInventory);
  watch(`retail_platform/customers/${retailerId}`, callbacks.onCustomers);
  watch(`retail_platform/social_account_status/${retailerId}`, callbacks.onSocialStatus);
  return true;
}
