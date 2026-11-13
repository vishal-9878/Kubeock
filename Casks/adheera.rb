cask "adheera" do
  arch arm: "arm64", intel: "x86_64"

  version "0.6.0"
  sha256 arm:   "4dbf5c73d4e0ca3ebe5524f99a2bbd9286b39eb74cbe4ccc1e44f93fdf4a2461",
         intel: "7b9a33ca52d34008b10a15cdc9c9c64389bfb414fc3a43110118c9073348c8c6"

  url "https://github.com/vishal-9878/adheera/releases/download/v#{version}/adheera-#{version}-macos-#{arch}.pkg"
  name "Adheera"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/adheera"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "adheera-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.adheera", "io.github.vishal-9878.dctl"],
            delete:  [
              "/Applications/adheera.app",
              "/usr/local/bin/adheera",
              "/usr/local/bin/adheera-ui",
              "/usr/local/lib/adheera",
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/adheera",
    "~/.config/adheera",
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
