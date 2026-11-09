cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.15"
  sha256 arm:   "40bb92f8e8ed79b1429a4e6caf2e023d0ea8b009ae7a9f3ec5499883ef47c02b",
         intel: "ed0e152759aac7f5d16715206a40c94cfd55cded0f55cf9dd834115bcf522219"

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
