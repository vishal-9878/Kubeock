cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.5.1"
  sha256 arm:   "2207362630c88c4bcda95466ae7ea3b153e0a09e8ebe3c644819a9ad0d5c1b37",
         intel: "e75402e526c4d41cb626d08ef25a55e296fd88cbacaa25be3a172b2247f8a264"

  url "https://github.com/vishal-9878/dctl/releases/download/v#{version}/dctl-#{version}-macos-#{arch}.pkg"
  name "dctl"
  desc "Agentless desktop app for Docker and PM2 on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dctl"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dctl-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: "io.github.vishal-9878.dctl",
            delete:  [
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
