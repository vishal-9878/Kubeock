cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.17"
  sha256 arm:   "8a5f332b6b5c02c173a63a85173bcffc5cd2c64429ded1cb0ccccca7e1d14118",
         intel: "2a7dafbc9dd108f0b585fe8ee6de35f6a0204cbf0d3b75d8e38da7ebc27f6377"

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
