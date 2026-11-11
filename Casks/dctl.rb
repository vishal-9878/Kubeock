cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.23"
  sha256 arm:   "a5c34b408ee68abadc375d7f7ce0bd4d180246c0f01ed0c48d893d16383ca116",
         intel: "cde84cdc5f7dec7a563aa49a9191c5d540fcff5c0e7c46278217fb3558a28b99"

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
