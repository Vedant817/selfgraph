import * as module from "node:module";

const missing = () => Object.assign(new Error("Cannot find package 'kuzu'"), { code: "ERR_MODULE_NOT_FOUND" });

if (module.registerHooks)
  module.registerHooks({
    resolve(specifier, context, next) {
      if (specifier === "kuzu") throw missing();
      return next(specifier, context);
    },
  });
else
  module.register(
    `data:text/javascript,export async function resolve(specifier, context, next) {
      if (specifier === "kuzu")
        throw Object.assign(new Error("Cannot find package 'kuzu'"), { code: "ERR_MODULE_NOT_FOUND" });
      return next(specifier, context);
    }`,
  );
