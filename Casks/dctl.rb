cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.5.2"
  sha256 arm:   "22d36fbe05c8f40167629fbc70c1ffbfb457a54f502a2262ac8eb3059acffc0d",
         intel: "22bb95917205d61da8803c366360c6c4bf34f09a3c5c8ee660e08aa5dcb20c3b"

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
