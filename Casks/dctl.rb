cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.19"
  sha256 arm:   "fced10fbf6c2b42d96ef554afb293666d9ac71cbc9c02661f21046194093a31e",
         intel: "54d31c2a17ed6d98e1522c95081b91a37b74568a08833fa70d8c5c7c2cf9ecc0"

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
