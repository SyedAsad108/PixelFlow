export { demo as client, removeLocal, resume } from "./demo";
export const live: boolean = false;
export const signOut = () => undefined;
export const signIn = async () => undefined;
export const authenticate = async () => true;
export const ensureSession = async () => true;
export const onSessionExpired: (fn: () => void) => () => void = () => () =>
  undefined;
