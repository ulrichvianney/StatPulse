// Tests unitaires et de composants (Jest + React Native Testing Library).
module.exports = {
  preset: "jest-expo",
  setupFiles: ["./jest.setup.js"],
  moduleNameMapper: {
    "\\.css$": "<rootDir>/test/style-stub.js",
    "^@/(.*)$": "<rootDir>/src/$1",
  },
  // pnpm : les paquets sont sous node_modules/.pnpm/<nom>@<version>/node_modules/<nom>
  transformIgnorePatterns: [
    "node_modules/(?!(?:\\.pnpm/[^/]+/node_modules/)?((jest-)?react-native|@react-native(-community)?|expo(nent)?|@expo(nent)?/.*|@expo-google-fonts/.*|react-navigation|@react-navigation/.*|@sentry/react-native|native-base|react-native-svg|uniwind|@statpulse/.*|@tanstack/.*|standard-navigation))",
  ],
  testPathIgnorePatterns: ["/node_modules/", "/e2e/"],
};
