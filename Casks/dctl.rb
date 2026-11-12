cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.26"
  sha256 arm:   "08ccddfca5c3b097015edb4cb108ee2d40ccf2d18f9ba650b58f55d1552bd896",
         intel: "7175b39462b95b0be78ea022ea23b4fc8281bbc4a481c79f74eac0373c4a6207"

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
